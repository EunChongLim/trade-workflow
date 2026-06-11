"""RunHistory — 캔버스 키 바인딩 + JSONL 영속 ring buffer (스펙 2026-06-12 §1).

AI 패널 ``read_backtest_result``의 데이터원 (ADR 0010 → 캔버스 스코프화 개정).
``workspace``(캔버스 키)·``run_id``를 기록해 "현재 캔버스의 최신 런" 조회를
지원하고, ``path`` 주입 시 JSONL append 영속(재시작 생존, 로드 시 tail compact).
거래 행은 50개 절단·복제 컬럼 strip (LLM 컨텍스트 보호 — 기존 정책 유지).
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

_TRADE_ROW_CAP = 50
DEFAULT_MAXLEN = 50  # 전역 50 — 캔버스별 별도 캡 없음 (스펙 §1)


@dataclass
class RunRecord:
    at: datetime
    run_id: str
    workspace: str | None  # 캔버스 키 — None=외부 호출(워크스페이스 미상)
    reference_time: date | None
    node_row_counts: dict[str, int]
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)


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
    ) -> RunRecord:
        trade_ids = [n.id for n in spec.nodes if n.type == "trade"]
        summaries = []
        _STRIP = frozenset({"metrics", "diagnostics", "ohlcv", "equity_curve", "capital_curve"})
        for node_id in trade_ids:
            rows = result.node_results.get(node_id, [])
            light = [
                {
                    k: v.isoformat() if isinstance(v, date) else v
                    for k, v in r.items()
                    if k not in _STRIP
                }
                for r in rows[:_TRADE_ROW_CAP]
            ]
            summaries.append({
                "node_id": node_id,
                "trade_count": len(rows),
                "metrics": (rows[0].get("metrics") if rows else None) or {},
                "diagnostics": (rows[0].get("diagnostics") if rows else None) or {},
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
