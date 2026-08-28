"""RunHistory — 캔버스 키 바인딩 + JSONL 영속 ring buffer (스펙 2026-06-12 §1).

AI 패널 ``read_backtest_result``와 실행 이력 REST(``/run-history``)의 공용
데이터원 (ADR 0010 → 캔버스 스코프화 개정 → 이력 사용자 1급 승격).
``workspace``(캔버스 키)·``run_id``를 기록해 "현재 캔버스의 최신 런" 조회를
지원하고, ``path`` 주입 시 JSONL append 영속(재시작 생존, 로드 시 tail compact).

저장은 전량 — 거래 50건 절단·curve strip은 LLM 소비자 사정이므로
``chat/tools.py`` read-time 투영으로 이동 (.scratch/streamsets-ux/issues/03).
거래 행 안의 복제 컬럼(행마다 같은 metrics/ohlcv/curve) strip만 저장 시 유지.
``spec_nodes`` 스냅샷으로 "이 런이 어떤 정의에서 나왔나"에 항상 답한다.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .nodes.pipeline import PipelineResult, PipelineSpec

logger = logging.getLogger(__name__)

DEFAULT_MAXLEN = 50  # 전역 — 캔버스별 별도 캡 없음 (스펙 §1)


@dataclass
class RunRecord:
    at: datetime
    run_id: str
    workspace: str | None  # 캔버스 키 — None=외부 호출(워크스페이스 미상)
    reference_time: date | None
    node_row_counts: dict[str, int]
    # 실행을 **요청한** 대화의 캔버스 키 — AI가 draft 대화에서 ai/exp-1을 돌리면
    # workspace="ai/exp-1", origin="draft". 원 캔버스 실험 목록 편입의 근거
    # (.scratch/ai-panel-backlog/issues/09). None=사용자 직접 실행(요청 주체 =
    # workspace 자신)이거나 이 필드가 없던 시절의 기록.
    origin: str | None = None
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)
    # 스펙 스냅샷 — 노드별 {id, type, params} + edges (구 스키마 라인은 빈 리스트).
    # edges는 이력 모달 플로우 시각화용 (.scratch/history-monitor-merge/issues/01).
    spec_nodes: list[dict[str, Any]] = field(default_factory=list)
    spec_edges: list[dict[str, Any]] = field(default_factory=list)
    # 실험 카운터 (.scratch/product-benchmark/issues/06 C) — 0 = 이 필드가
    # 없던 시절의 기록(미상). 파라미터 탐색을 아무도 세어주지 않아 "A35 채택이
    # 진짜 발견인지 그 구간 과적합인지"를 가를 정보가 없던 것을 메운다.
    experiment_index: int = 0  # 이 캔버스에서 몇 번째 백테스트인가
    in_sample_repeat: int = 0  # 직전 런과 같은 구간을 연속 몇 회째 돌렸나(1=처음)


def backtest_period(spec_nodes: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """스펙 스냅샷에서 백테스트 구간(start~end)을 읽는다. 없으면 (None, None).

    이력 목록의 기간 컬럼과 in-sample 반복 판정의 공통 출처 — 스냅샷에서 읽으므로
    이 기능 이전에 기록된 런에도 소급 적용된다. trade 노드가 여럿이면 첫 번째.
    라이브 모드처럼 구간이 없는 런은 **지어내지 않고 비운다**.
    """
    for n in spec_nodes:
        if n.get("type") != "trade":
            continue
        params = n.get("params") or {}
        start, end = params.get("start_date"), params.get("end_date")
        if start and end:
            return str(start), str(end)
    return None, None


def spec_fingerprint(
    spec_nodes: list[dict[str, Any]], spec_edges: list[dict[str, Any]]
) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    """스펙 스냅샷의 **의미 있는 내용**만 뽑은 비교 지문.

    in-sample 반복 판정의 "같은 스펙인가"를 결정한다. 비교 대상은 프론트
    스펙 diff(``spec-diff.ts``, 이슈 08)와 같은 자리 — 노드 ``id·type·params·
    disabled``와 엣지 ``source·target``이다. 여기에 엣지 ``target_port``(역할
    포트)를 더한다: 발굴↔청산 재배선은 전략이 달라지는 차이라 같은 실험으로
    셀 수 없다(경고를 덜 띄우는 방향이라 안전하다).

    **정렬·키 순서는 무의미한 차이**라 정규화한다 — 그런 잡음으로 "다른 스펙"이
    되면 진짜 반복에 경고가 안 뜬다(반대 방향 고장). 캔버스 좌표는 애초에
    ``NodeSpec``에 없어(프론트 전용) 지문에 닿지 않는다.
    """
    nodes = tuple(sorted(
        (
            str(n.get("id")),
            str(n.get("type")),
            json.dumps(n.get("params") or {}, sort_keys=True, default=str),
            bool(n.get("disabled")),
        )
        for n in spec_nodes
    ))
    edges = tuple(sorted(
        (
            str(e.get("source")),
            str(e.get("target")),
            str(e.get("target_port") or ""),
        )
        for e in spec_edges
    ))
    return nodes, edges


def _to_json_line(rec: RunRecord) -> str:
    d = asdict(rec)
    d["at"] = rec.at.isoformat()
    d["reference_time"] = rec.reference_time.isoformat() if rec.reference_time else None
    return json.dumps(d, ensure_ascii=False)


def _from_json_line(line: str) -> RunRecord | None:
    try:
        d = json.loads(line)
        return RunRecord(
            at=datetime.fromisoformat(d["at"]),
            run_id=d["run_id"],
            workspace=d.get("workspace"),
            reference_time=(
                date.fromisoformat(d["reference_time"]) if d.get("reference_time") else None
            ),
            node_row_counts=d.get("node_row_counts") or {},
            origin=d.get("origin"),
            trade_summaries=d.get("trade_summaries") or [],
            spec_nodes=d.get("spec_nodes") or [],
            spec_edges=d.get("spec_edges") or [],
            experiment_index=int(d.get("experiment_index") or 0),
            in_sample_repeat=int(d.get("in_sample_repeat") or 0),
        )
    except (ValueError, KeyError, TypeError):
        return None  # 손상 라인 관용 skip — store.py _read 패턴


def _stamp_experiment(
    result: PipelineResult,
    trade_ids: list[str],
    index: int,
    repeat: int,
    period: tuple[str | None, str | None],
) -> None:
    """이번 런의 실험 카운터를 결과 행의 ``metrics``에 찍는다 — in-place.

    "이 캔버스에서 N번째 백테스트"는 **이력에 기록되는 순간 생기는 사실**이고
    그 사실의 유일한 소유자가 여기다. 결과 패널이 이력을 따로 조회하지 않고도
    같은 배지를 말할 수 있게, 기록과 동시에 그 런의 지표에 남긴다
    (.scratch/product-benchmark/issues/06 C).

    행마다 metrics dict가 따로라(``_build_trades_df``가 행별 복사) 전 행에 찍는다.
    """
    info = {
        "index": index,
        "in_sample_repeat": repeat,
        "period_start": period[0],
        "period_end": period[1],
    }
    for node_id in trade_ids:
        for row in result.node_results.get(node_id, []):
            metrics = row.get("metrics")
            if isinstance(metrics, dict):
                metrics["experiment"] = dict(info)


def _build_summaries(
    result: PipelineResult,
    trade_ids: list[str],
    daily_node_counts: dict[str, list[dict[str, Any]]] | None,
) -> list[dict[str, Any]]:
    """trade 노드별 저장 요약 — 거래는 전량, 행 안의 복제 컬럼만 strip."""
    # 행마다 중복되는 무거운 컬럼만 strip — 정보 손실 없음 (top-level 보존)
    _STRIP = frozenset({
        "metrics", "diagnostics", "ohlcv",
        "equity_curve", "capital_curve", "daily_node_counts",
    })
    summaries: list[dict[str, Any]] = []
    for node_id in trade_ids:
        rows = result.node_results.get(node_id, [])
        light = [
            {
                k: v.isoformat() if isinstance(v, date) else v
                for k, v in r.items()
                if k not in _STRIP
            }
            for r in rows
        ]
        summaries.append({
            "node_id": node_id,
            "trade_count": len(rows),
            "metrics": (rows[0].get("metrics") if rows else None) or {},
            "diagnostics": (rows[0].get("diagnostics") if rows else None) or {},
            "equity_curve": (rows[0].get("equity_curve") if rows else None) or [],
            "capital_curve": (rows[0].get("capital_curve") if rows else None) or [],
            "daily_node_counts": (
                ((rows[0].get("daily_node_counts") if rows else None) or [])
                or (daily_node_counts or {}).get(node_id)
                or []
            ),
            "trades": light,
        })
    return summaries


class RunHistory:
    def __init__(self, maxlen: int = DEFAULT_MAXLEN, path: Path | None = None) -> None:
        self._records: deque[RunRecord] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._path = Path(path) if path is not None else None
        if self._path is not None:
            self._load_and_compact()

    def _load_and_compact(self) -> None:
        """시작 시 tail maxlen 로드 + 파일을 그 내용으로 rewrite(무한 증가 방지)."""
        assert self._path is not None
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except (FileNotFoundError, OSError):
            return
        loaded = [r for r in (_from_json_line(ln) for ln in lines) if r is not None]
        for rec in loaded[-self._records.maxlen:]:  # type: ignore[operator]
            self._records.append(rec)
        try:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                "".join(_to_json_line(r) + "\n" for r in self._records),
                encoding="utf-8",
            )
            tmp.replace(self._path)
        except OSError:
            # compact 실패는 "이번에 못 줄임"일 뿐 — 로드된 레코드는 유지하고
            # 기동을 막지 않는다 (다음 기동에서 재시도).
            logger.warning("run_history compact 실패 — 기동 계속", exc_info=True)

    def record(
        self,
        spec: PipelineSpec,
        result: PipelineResult,
        workspace: str | None = None,
        daily_node_counts: dict[str, list[dict[str, Any]]] | None = None,
        origin: str | None = None,
    ) -> RunRecord:
        """실행 결과를 기록한다.

        ``daily_node_counts``: API 계층이 진행 이벤트에서 누적한 trade 노드별
        일별 카운트 — 거래 0건 런은 trade 결과 행이 없어 행-lift가 유실되므로
        그 폴백. 행에 실려 있으면(정상 런) 행-lift가 단일 진실로 우선한다.

        ``origin``: 실행을 요청한 대화의 캔버스 키(AI 대리 실행) — 조회
        (``list_for``/``latest_for``)에서 그 캔버스의 목록에 편입된다.
        실험 카운터는 여기 관여하지 않는다: 순번·in-sample 반복은 실행된
        캔버스(workspace)의 사실이다.
        """
        trade_ids = [n.id for n in spec.nodes if n.type == "trade"]
        spec_dump = spec.model_dump(mode="json")
        spec_nodes = spec_dump.get("nodes", [])
        spec_edges = spec_dump.get("edges", [])
        at = datetime.now(timezone.utc)

        # 카운터 산출 → 결과 metrics 스탬프 → 요약 build 순서를 한 락 안에서.
        # 순번은 "이 deque에 append되는 순간" 확정되는 사실이라 조회와 append가
        # 갈라지면 동시 실행에서 같은 번호가 두 번 나올 수 있다.
        with self._lock:
            index, repeat, period = self._next_experiment_locked(
                workspace, spec_nodes, spec_edges
            )
            _stamp_experiment(result, trade_ids, index, repeat, period)
            rec = RunRecord(
                at=at,
                run_id=at.strftime("%Y%m%dT%H%M%S%f"),
                workspace=workspace,
                reference_time=spec.reference_time,
                node_row_counts={
                    nid: len(rows) for nid, rows in result.node_results.items()
                },
                origin=origin,
                trade_summaries=_build_summaries(result, trade_ids, daily_node_counts),
                spec_nodes=spec_nodes,
                spec_edges=spec_edges,
                experiment_index=index,
                in_sample_repeat=repeat,
            )
            self._records.append(rec)
            if self._path is not None:
                try:
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    with self._path.open("a", encoding="utf-8") as f:
                        f.write(_to_json_line(rec) + "\n")
                except (OSError, TypeError, ValueError):
                    # 영속 실패는 비치명 — in-memory 기록은 유지
                    # (성공한 백테스트 응답을 디스크 사정으로 깨지 않는다)
                    logger.warning(
                        "run_history 영속 실패 — 메모리 기록만 유지", exc_info=True
                    )
        return rec

    def _next_experiment_locked(
        self,
        workspace: str | None,
        spec_nodes: list[dict[str, Any]],
        spec_edges: list[dict[str, Any]],
    ) -> tuple[int, int, tuple[str | None, str | None]]:
        """이번 런의 (순번, in-sample 반복 회수, 구간). 락 보유 상태에서만 호출.

        순번은 "직전 런의 번호 + 1" — ring buffer가 옛 런을 밀어내도 되돌아가지
        않는다(retained 개수로 세면 eviction마다 번호가 줄어든다). 번호를 모르는
        구 기록만 남았으면 retained 개수로 폴백한다.

        in-sample 반복은 **같은 기간 + 같은 스펙**일 때만 센다. 기간만 보고 세면
        우회 토글(이슈 07)·파라미터 탐색처럼 "한 비트만 다른 A/B" — 그 기능들의
        본래 용도 — 를 하는 순간 「OOS 미검증」 경고가 자동으로 떠서 두 기능이
        서로를 방해한다. 경고는 *아무것도 안 바꾸고 같은 구간을 다시 돌릴 때*의
        신호여야 한다.
        """
        period = backtest_period(spec_nodes)
        prior = [r for r in self._records if r.workspace == workspace]
        last = prior[-1] if prior else None
        index = (last.experiment_index or len(prior)) + 1 if last else 1
        repeat = 1
        if (
            last is not None
            and period != (None, None)
            and backtest_period(last.spec_nodes) == period
            and last.spec_nodes  # 스냅샷 없는 구 기록과는 동일을 주장할 수 없다
            and spec_fingerprint(spec_nodes, spec_edges)
            == spec_fingerprint(last.spec_nodes, last.spec_edges)
        ):
            repeat = (last.in_sample_repeat or 1) + 1
        return index, repeat, period

    def latest(self, index: int = 0) -> RunRecord | None:
        """전역 최신 — index=0이 가장 최근. 범위 밖이면 None."""
        with self._lock:
            if index < 0 or index >= len(self._records):
                return None
            return self._records[len(self._records) - 1 - index]

    @staticmethod
    def _belongs_to(rec: RunRecord, workspace: str) -> bool:
        """이 런이 해당 캔버스의 목록에 속하는가 — 실행된 캔버스이거나, 그
        캔버스의 대화에서 요청된 대리 실행(origin)이거나 (이슈 09). 사용자
        표면(GET /run-history)과 AI 도구(list_runs·read_backtest_result)가
        같은 술어를 타야 둘이 다른 목록을 보지 않는다."""
        return rec.workspace == workspace or rec.origin == workspace

    def latest_for(self, workspace: str, index: int = 0) -> RunRecord | None:
        """해당 캔버스 키의 최신 — index=0이 가장 최근. 없으면 None."""
        if index < 0:
            return None
        with self._lock:
            matched = [r for r in reversed(self._records) if self._belongs_to(r, workspace)]
        return matched[index] if index < len(matched) else None

    def list_for(self, workspace: str) -> list[RunRecord]:
        """해당 캔버스 키의 전체 이력 — 최신순. 실행 이력 REST의 데이터원."""
        with self._lock:
            return [r for r in reversed(self._records) if self._belongs_to(r, workspace)]

    def find(self, run_id: str) -> RunRecord | None:
        """run_id로 단건 조회 — 이력 상세 API용. 없으면 None."""
        with self._lock:
            for r in reversed(self._records):
                if r.run_id == run_id:
                    return r
        return None
