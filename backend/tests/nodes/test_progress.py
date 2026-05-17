"""_ProgressSink 스로틀 계약 — 첫 tick과 완료(done==total)는 항상,
중간은 min_interval 시간 제한 (주입 clock으로 결정적 검증).

cancel 채널: sink가 cancel_event를 실으면 tick()/raise_if_cancelled()가
스로틀과 무관하게 매 호출 PipelineCancelledError를 던진다 (단일 협력적
중단 채널 — 깊은 호출부는 report_progress 또는 raise_if_cancelled만 부른다)."""

import threading

import pytest

from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.nodes.progress import (
    _ProgressSink,
    raise_if_cancelled,
    restore_sink,
    set_sink,
)


def test_first_and_last_always_emit_middle_is_time_throttled():
    t = {"v": 0.0}
    events: list[dict] = []
    sink = _ProgressSink(
        "n", events.append, min_interval=10.0, clock=lambda: t["v"]
    )

    t["v"] = 0.0
    sink.tick(1, 100)  # 첫 tick → 항상 발행
    t["v"] = 1.0
    sink.tick(2, 100)  # 간격 미달 → 억제
    t["v"] = 2.0
    sink.tick(3, 100)  # 억제
    t["v"] = 12.0
    sink.tick(50, 100)  # 간격 경과 → 발행
    t["v"] = 12.5
    sink.tick(100, 100)  # 완료(done==total) → 간격 무관 항상 발행

    dones = [e["done"] for e in events]
    assert dones == [1, 50, 100]
    assert all(e["type"] == "node_progress" and e["node_id"] == "n" for e in events)


def test_unit_defaults_to_jongmok_and_is_carried_through():
    """node_progress에 unit 동봉 — 기본 '종목'(기존 per-ticker 호출부 불변),
    명시 시 그대로(백테스트 '일'). FE가 done/total {unit} 렌더."""
    from swing_trader.nodes.progress import report_progress, restore_sink, set_sink

    events: list[dict] = []
    prev = set_sink("n", events.append, min_interval=0.0)
    try:
        report_progress(1, 10)  # unit 생략 → 기본
        report_progress(2, 10, label="2025-01-08", unit="일")
    finally:
        restore_sink(prev)

    assert events[0]["unit"] == "종목"  # 백워드-호환
    assert events[1]["unit"] == "일" and events[1]["label"] == "2025-01-08"


def test_min_interval_zero_emits_every_tick():
    events: list[dict] = []
    sink = _ProgressSink("n", events.append, min_interval=0.0)
    for i in range(1, 6):
        sink.tick(i, 5)
    assert [e["done"] for e in events] == [1, 2, 3, 4, 5]


# ─────────────────────────────────────────────────────────────────────
# cancel 채널 — sink가 cancel_event를 실으면 tick/raise_if_cancelled가
# 스로틀 무관 매 호출 PipelineCancelledError
# ─────────────────────────────────────────────────────────────────────


def test_tick_raises_when_cancel_event_set_even_when_throttled():
    """스로틀로 emit이 억제될 호출에서도 cancel은 즉시 raise (스로틀보다 위)."""
    t = {"v": 0.0}
    events: list[dict] = []
    cancel = threading.Event()
    sink = _ProgressSink(
        "n",
        events.append,
        min_interval=10.0,
        clock=lambda: t["v"],
        cancel_event=cancel,
    )

    sink.tick(1, 100)  # 첫 tick — 정상 발행
    assert [e["done"] for e in events] == [1]

    cancel.set()
    t["v"] = 1.0  # 간격 미달 → 평소라면 스로틀로 억제될 호출
    with pytest.raises(PipelineCancelledError):
        sink.tick(2, 100)
    # cancel이 스로틀보다 먼저라 추가 발행 없음
    assert [e["done"] for e in events] == [1]


def test_sink_raise_if_cancelled_no_op_without_event_or_when_unset():
    sink_no_event = _ProgressSink("n", lambda e: None)
    sink_no_event.raise_if_cancelled()  # cancel_event 없음 → no-op

    cancel = threading.Event()
    sink = _ProgressSink("n", lambda e: None, cancel_event=cancel)
    sink.raise_if_cancelled()  # unset → no-op

    cancel.set()
    with pytest.raises(PipelineCancelledError, match="at pykrx loop"):
        sink.raise_if_cancelled(where="pykrx loop")


def test_module_raise_if_cancelled_reads_thread_local_sink():
    """깊은 호출부는 progress 없이 raise_if_cancelled()만 불러도 중단된다."""
    raise_if_cancelled()  # sink 미바인딩 → no-op (예외 없음)

    cancel = threading.Event()
    prev = set_sink("nX", lambda e: None, cancel_event=cancel)
    try:
        raise_if_cancelled()  # unset → no-op
        cancel.set()
        with pytest.raises(PipelineCancelledError):
            raise_if_cancelled(where="deep call")
    finally:
        restore_sink(prev)


def test_report_progress_raises_when_bound_sink_cancelled():
    """report_progress가 이미 있는 루프는 0 호출부로 cancel 커버 (tick이 체크)."""
    from swing_trader.nodes.progress import report_progress

    cancel = threading.Event()
    prev = set_sink("nX", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        report_progress(1, 10)  # 정상
        cancel.set()
        with pytest.raises(PipelineCancelledError):
            report_progress(2, 10)
    finally:
        restore_sink(prev)
