"""RunHistory — 최근 파이프라인 실행 결과 ring buffer.

AI 패널의 ``read_backtest_result`` 도구가 pull 모델로 읽는 데이터원 (ADR 0010).
in-memory(프로세스 생존 동안)·스레드 안전. 거래 행이 수백 개일 수 있어
LLM 컨텍스트 보호를 위해 행은 50개로 절단하고 행별 복제 컬럼(metrics/diagnostics)은
대표 1개만 보관한다.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from .nodes.pipeline import PipelineResult, PipelineSpec

_TRADE_ROW_CAP = 50


@dataclass
class RunRecord:
    at: datetime
    reference_time: date | None
    node_row_counts: dict[str, int]
    trade_summaries: list[dict[str, Any]] = field(default_factory=list)


class RunHistory:
    def __init__(self, maxlen: int = 5) -> None:
        self._records: deque[RunRecord] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, spec: PipelineSpec, result: PipelineResult) -> None:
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
        rec = RunRecord(
            at=datetime.now(timezone.utc),
            reference_time=spec.reference_time,
            node_row_counts={nid: len(rows) for nid, rows in result.node_results.items()},
            trade_summaries=summaries,
        )
        with self._lock:
            self._records.append(rec)

    def latest(self, index: int = 0) -> RunRecord | None:
        """index=0이 가장 최근. 범위 밖이면 None."""
        with self._lock:
            if index < 0 or index >= len(self._records):
                return None
            return self._records[len(self._records) - 1 - index]
