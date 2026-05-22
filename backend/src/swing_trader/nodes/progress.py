"""노드 내부(주로 DataSource 종목 루프) 세부 진행 + 협력적 중단의 단일 채널.

DataSource 메서드는 ``ExecutionContext``를 받지 않으므로, Pipeline이 노드를
실행하는 워커 스레드에 sink를 바인딩하고(레벨 병렬에서 워커=노드 1:1) 깊은
호출부(``PyKrxDataSource`` 종목 루프)는 ``report_progress`` 또는
``raise_if_cancelled``만 부르면 된다. sink가 없으면 완전 no-op.

수천 종목이면 이벤트가 폭주하므로 sink가 시간 기반 스로틀 — 단 첫 tick과
완료(tick done==total)는 항상 발행해 UI가 시작/종료를 놓치지 않는다. 또한
버퍼에 도메인 payload(partial_trades/daily_node_counts)가 실린 tick도
스로틀을 우회한다 — 저빈도 신호라 폭주 대상이 아니며 즉시 보여야 한다.

cancel: sink가 ``cancel_event``를 실으면 ``tick()``과 ``raise_if_cancelled()``
가 **스로틀과 무관하게 매 호출** ``PipelineCancelledError``를 던진다. 이미
``report_progress``를 부르는 루프는 호출부 추가 없이 중단되고, progress가
무의미한 루프는 ``raise_if_cancelled()`` 한 줄로 같은 채널에 합류한다. 모든
노드가 이 단일 채널을 통해 협력적으로 중단된다 (``ExecutionContext`` 별도
체크 없음).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from .errors import PipelineCancelledError

_local = threading.local()

EmitFn = Callable[[dict[str, Any]], None]


class _ProgressSink:
    def __init__(
        self,
        node_id: str,
        emit: EmitFn,
        min_interval: float = 0.4,
        clock: Callable[[], float] = time.monotonic,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._node_id = node_id
        self._emit = emit
        self._min_interval = min_interval
        self._clock = clock
        self._last_emit: float | None = None
        self._cancel_event = cancel_event
        # Trade 노드 라이브 모니터링용 buffer — 매 trade 행을 즉시 emit하지
        # 않고 다음 tick과 합쳐 송출. 버퍼가 비지 않은 tick은 스로틀을
        # 우회해 즉시 emit하므로 거래 행이 끝까지 묶이지 않는다. is_last
        # (완료) tick은 항상 emit이라 영업일 종료 시 buffer 비움 보장.
        self._partial_trades_buffer: list[dict[str, Any]] = []
        # 그 영업일 sub-pipeline 노드별 통과 카운트(라이브 깔때기). 같은
        # buffer 패턴 — 다음 tick이 스로틀 우회해 flush, 누락 0 보장.
        self._daily_node_counts_buffer: list[dict[str, Any]] = []

    def raise_if_cancelled(self, where: str = "") -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise PipelineCancelledError(
                f"Pipeline cancelled{(' at ' + where) if where else ''}"
            )

    def buffer_partial_trades(self, trades: list[dict[str, Any]]) -> None:
        if trades:
            self._partial_trades_buffer.extend(trades)

    def buffer_daily_node_counts(self, entries: list[dict[str, Any]]) -> None:
        if entries:
            self._daily_node_counts_buffer.extend(entries)

    def tick(
        self,
        done: int,
        total: int,
        label: str | None = None,
        unit: str = "종목",
    ) -> None:
        # cancel은 스로틀보다 위 — 억제될 호출에서도 즉시 중단
        self.raise_if_cancelled()
        is_first = self._last_emit is None
        is_last = total is not None and done >= total
        # 버퍼에 실린 도메인 payload(partial_trades/daily_node_counts)는
        # 저빈도 신호 — 스로틀은 고빈도 bare progress tick의 폭주만 막으면
        # 되므로 payload가 있으면 우회해 즉시 송출한다. 없으면(DataSource
        # 종목 루프 등) 종전대로 시간 스로틀.
        has_payload = bool(
            self._partial_trades_buffer or self._daily_node_counts_buffer
        )
        now = self._clock()
        if not (
            is_first
            or is_last
            or has_payload
            or (now - (self._last_emit or 0.0)) >= self._min_interval
        ):
            return
        self._last_emit = now
        payload: dict[str, Any] = {
            "type": "node_progress",
            "node_id": self._node_id,
            "done": done,
            "total": total,
            "label": label,
            "unit": unit,
        }
        if self._partial_trades_buffer:
            payload["partial_trades"] = self._partial_trades_buffer
            self._partial_trades_buffer = []
        if self._daily_node_counts_buffer:
            payload["daily_node_counts"] = self._daily_node_counts_buffer
            self._daily_node_counts_buffer = []
        self._emit(payload)


def set_sink(
    node_id: str,
    emit: EmitFn,
    *,
    cancel_event: threading.Event | None = None,
    **kw: Any,
) -> _ProgressSink | None:
    """현재 스레드 sink 설정. 이전 sink(중첩 메타용)를 반환 — finally에서 복원."""
    prev = getattr(_local, "sink", None)
    _local.sink = _ProgressSink(node_id, emit, cancel_event=cancel_event, **kw)
    return prev


def restore_sink(prev: _ProgressSink | None) -> None:
    _local.sink = prev


def report_progress(
    done: int,
    total: int,
    label: str | None = None,
    unit: str = "종목",
) -> None:
    """깊은 호출부(DataSource 종목 루프 등)에서 호출. sink 없으면 no-op.

    ``unit``은 진행 단위(기본 "종목"; 백테스트 일자 루프는 "일"). FE가
    ``done/total {unit}``으로 렌더. cancel_event가 set돼 있으면 (스로틀
    무관) PipelineCancelledError를 던진다.
    """
    sink = getattr(_local, "sink", None)
    if sink is not None:
        sink.tick(done, total, label, unit)


def report_partial_trades(trades: list[dict[str, Any]]) -> None:
    """Trade 노드 라이브 모니터링용 — 새로 발생한 체결 거래(들)을 buffer에
    누적. 다음 ``report_progress`` tick과 합쳐 frontend로 송출.

    행 형태: ``{action, ticker, date(ISO), price, qty, reason?, name?}``.
    sink 없으면 no-op — 단위 테스트·CLI 호출에서 안전.
    """
    sink = getattr(_local, "sink", None)
    if sink is not None:
        sink.buffer_partial_trades(trades)


def report_daily_node_counts(
    date_iso: str, items: list[dict[str, Any]]
) -> None:
    """그 영업일 sub-pipeline 노드별 통과 행 수를 buffer에 누적. 다음 tick과
    합쳐 송출. 한 entry = ``{date, items}`` 한 묶음(영업일 1회).

    items 행 형태: ``{node_id, type, count}``. sink 없으면 no-op.
    """
    sink = getattr(_local, "sink", None)
    if sink is not None and items:
        sink.buffer_daily_node_counts([{"date": date_iso, "items": items}])


def raise_if_cancelled(where: str = "") -> None:
    """깊은 호출부에서 progress 없이 cancel만 체크. sink 없으면 no-op.

    progress가 무의미하거나 호출 빈도가 낮은 루프(소스 메타 fetch, 메타 노드
    시점 순회 등)가 ``report_progress`` 대신 부른다 — 같은 단일 cancel 채널.
    """
    sink = getattr(_local, "sink", None)
    if sink is not None:
        sink.raise_if_cancelled(where)
