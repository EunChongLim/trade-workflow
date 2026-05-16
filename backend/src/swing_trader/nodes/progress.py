"""노드 내부(주로 DataSource 종목 루프) 세부 진행을 보고하는 스레드-로컬 채널.

DataSource 메서드는 ``ExecutionContext``를 받지 않으므로, Pipeline이 노드를
실행하는 워커 스레드에 sink를 바인딩하고(레벨 병렬에서 워커=노드 1:1) 깊은
호출부(``PyKrxDataSource`` 종목 루프)는 ``report_progress``만 부르면 된다.
sink가 없으면 완전 no-op.

수천 종목이면 이벤트가 폭주하므로 sink가 시간 기반 스로틀 — 단 첫 tick과
완료(tick done==total)는 항상 발행해 UI가 시작/종료를 놓치지 않는다.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

_local = threading.local()

EmitFn = Callable[[dict[str, Any]], None]


class _ProgressSink:
    def __init__(
        self,
        node_id: str,
        emit: EmitFn,
        min_interval: float = 0.4,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._node_id = node_id
        self._emit = emit
        self._min_interval = min_interval
        self._clock = clock
        self._last_emit: float | None = None

    def tick(self, done: int, total: int, label: str | None = None) -> None:
        is_first = self._last_emit is None
        is_last = total is not None and done >= total
        now = self._clock()
        if not (
            is_first
            or is_last
            or (now - (self._last_emit or 0.0)) >= self._min_interval
        ):
            return
        self._last_emit = now
        self._emit(
            {
                "type": "node_progress",
                "node_id": self._node_id,
                "done": done,
                "total": total,
                "label": label,
            }
        )


def set_sink(node_id: str, emit: EmitFn, **kw: Any) -> _ProgressSink | None:
    """현재 스레드 sink 설정. 이전 sink(중첩 메타용)를 반환 — finally에서 복원."""
    prev = getattr(_local, "sink", None)
    _local.sink = _ProgressSink(node_id, emit, **kw)
    return prev


def restore_sink(prev: _ProgressSink | None) -> None:
    _local.sink = prev


def report_progress(done: int, total: int, label: str | None = None) -> None:
    """깊은 호출부(DataSource 종목 루프 등)에서 호출. sink 없으면 no-op."""
    sink = getattr(_local, "sink", None)
    if sink is not None:
        sink.tick(done, total, label)
