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
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)
    # 스펙 스냅샷 — 노드별 {id, type, params} + edges (구 스키마 라인은 빈 리스트).
    # edges는 이력 모달 플로우 시각화용 (.scratch/history-monitor-merge/issues/01).
    spec_nodes: list[dict[str, Any]] = field(default_factory=list)
    spec_edges: list[dict[str, Any]] = field(default_factory=list)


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
            trade_summaries=d.get("trade_summaries") or [],
            spec_nodes=d.get("spec_nodes") or [],
            spec_edges=d.get("spec_edges") or [],
        )
    except (ValueError, KeyError, TypeError):
        return None  # 손상 라인 관용 skip — store.py _read 패턴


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
    ) -> RunRecord:
        """실행 결과를 기록한다.

        ``daily_node_counts``: API 계층이 진행 이벤트에서 누적한 trade 노드별
        일별 카운트 — 거래 0건 런은 trade 결과 행이 없어 행-lift가 유실되므로
        그 폴백. 행에 실려 있으면(정상 런) 행-lift가 단일 진실로 우선한다.
        """
        trade_ids = [n.id for n in spec.nodes if n.type == "trade"]
        summaries = []
        # 행마다 중복되는 무거운 컬럼만 strip — 정보 손실 없음 (top-level 보존)
        _STRIP = frozenset({
            "metrics", "diagnostics", "ohlcv",
            "equity_curve", "capital_curve", "daily_node_counts",
        })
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
        at = datetime.now(timezone.utc)
        rec = RunRecord(
            at=at,
            run_id=at.strftime("%Y%m%dT%H%M%S%f"),
            workspace=workspace,
            reference_time=spec.reference_time,
            node_row_counts={nid: len(rows) for nid, rows in result.node_results.items()},
            trade_summaries=summaries,
            spec_nodes=(_spec_dump := spec.model_dump(mode="json")).get("nodes", []),
            spec_edges=_spec_dump.get("edges", []),
        )
        with self._lock:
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

    def latest(self, index: int = 0) -> RunRecord | None:
        """전역 최신 — index=0이 가장 최근. 범위 밖이면 None."""
        with self._lock:
            if index < 0 or index >= len(self._records):
                return None
            return self._records[len(self._records) - 1 - index]

    def latest_for(self, workspace: str, index: int = 0) -> RunRecord | None:
        """해당 캔버스 키의 최신 — index=0이 가장 최근. 없으면 None."""
        if index < 0:
            return None
        with self._lock:
            matched = [r for r in reversed(self._records) if r.workspace == workspace]
        return matched[index] if index < len(matched) else None

    def list_for(self, workspace: str) -> list[RunRecord]:
        """해당 캔버스 키의 전체 이력 — 최신순. 실행 이력 REST의 데이터원."""
        with self._lock:
            return [r for r in reversed(self._records) if r.workspace == workspace]

    def find(self, run_id: str) -> RunRecord | None:
        """run_id로 단건 조회 — 이력 상세 API용. 없으면 None."""
        with self._lock:
            for r in reversed(self._records):
                if r.run_id == run_id:
                    return r
        return None
