"""_ProgressSink 스로틀 계약 — 첫 tick과 완료(done==total)는 항상,
중간은 min_interval 시간 제한 (주입 clock으로 결정적 검증)."""

from swing_trader.nodes.progress import _ProgressSink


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


def test_min_interval_zero_emits_every_tick():
    events: list[dict] = []
    sink = _ProgressSink("n", events.append, min_interval=0.0)
    for i in range(1, 6):
        sink.tick(i, 5)
    assert [e["done"] for e in events] == [1, 2, 3, 4, 5]
