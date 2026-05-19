"""공유 규칙 엔진 — 진입/청산 *결정*(의도) 단위 테스트.

ADR 0005(개정 2026-05-19): 엔진은 결정만, 체결가는 어댑터.
ADR 0001: 갭-체결 우선순위.
"""

from swing_trader.nodes.rule_engine import (
    Bar,
    EntryFillIntent,
    ExitIntent,
    decide_entry,
    decide_exit,
    select_entries,
)


def test_gap_down_through_stop_decides_stop_loss_at_open() -> None:
    # 시가가 stop 임계가(95)를 갭으로 관통 → stop_loss 결정, 체결 정책=open
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=88.0, high=92.0, low=85.0, close=90.0),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent == ExitIntent(reason="stop_loss", price_policy="open")


def test_gap_up_through_take_decides_take_at_open_overriding_stop() -> None:
    # 시가가 take(110)를 갭으로 관통 → 장중 stop 터치보다 우선, 체결=open
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=112.0, high=115.0, low=94.0, close=108.0),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent == ExitIntent(reason="take_profit", price_policy="open")


def test_intraday_stop_touch_decides_stop_at_threshold() -> None:
    # 갭 없음, 장중 저가가 stop(95) 터치 → 체결 정책=stop(임계가)
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=99.0, high=101.0, low=94.0, close=98.0),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent == ExitIntent(reason="stop_loss", price_policy="stop")


def test_intraday_take_touch_decides_take_at_threshold() -> None:
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=101.0, high=111.0, low=100.0, close=109.0),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent == ExitIntent(reason="take_profit", price_policy="take")


def test_same_bar_intraday_stop_and_take_prefers_stop_first() -> None:
    # 장중 stop·take 동시 충족(갭 없음) → 보수적으로 stop 우선
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=111.0, low=94.0, close=105.0),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent == ExitIntent(reason="stop_loss", price_policy="stop")


def test_time_exit_when_held_long_enough_and_no_price_trigger() -> None:
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=99.0, close=100.5),
        days_held=3,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=3,
    )
    assert intent == ExitIntent(reason="time", price_policy="close")


def test_no_trigger_returns_none() -> None:
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=99.0, close=100.5),
        days_held=1,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
        hold_days=10,
    )
    assert intent is None


def test_disabled_rules_are_skipped() -> None:
    # stop/take/hold 전부 None이면 어떤 트리거도 없음
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=1.0, high=999.0, low=0.5, close=500.0),
        days_held=999,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
    )
    assert intent is None


def test_entry_next_day_open_fills_at_open_policy() -> None:
    intent = decide_entry(
        entry_rule="next_day_open",
        bar=Bar(open=50.0, high=55.0, low=49.0, close=53.0),
        entry_limit_pct=None,
    )
    assert intent == EntryFillIntent(price_policy="open")


def test_entry_next_day_close_fills_at_close_policy() -> None:
    intent = decide_entry(
        entry_rule="next_day_close",
        bar=Bar(open=50.0, high=55.0, low=49.0, close=53.0),
        entry_limit_pct=None,
    )
    assert intent == EntryFillIntent(price_policy="close")


def test_entry_limit_fills_when_low_reaches_limit() -> None:
    # limit = 50 * (1 - 0.02) = 49.0 ; low(48) <= 49 → 체결, 정책=limit
    intent = decide_entry(
        entry_rule="limit_price",
        bar=Bar(open=50.0, high=51.0, low=48.0, close=50.5),
        entry_limit_pct=-0.02,
    )
    assert intent == EntryFillIntent(price_policy="limit")


def test_entry_limit_no_fill_when_low_above_limit() -> None:
    # limit = 49.0 ; low(49.5) > 49 → 미체결(None)
    intent = decide_entry(
        entry_rule="limit_price",
        bar=Bar(open=50.0, high=51.0, low=49.5, close=50.5),
        entry_limit_pct=-0.02,
    )
    assert intent is None


def test_select_entries_sorts_desc_and_takes_top_slots() -> None:
    rows = [
        {"ticker": "A", "score_x": 1.0},
        {"ticker": "B", "score_x": 3.0},
        {"ticker": "C", "score_x": 2.0},
    ]
    picked = select_entries(
        rows=rows, sort_by_column="score_x", slots=2, exclude_tickers=set()
    )
    assert [r["ticker"] for r in picked] == ["B", "C"]


def test_select_entries_excludes_held_or_queued() -> None:
    rows = [
        {"ticker": "A", "score_x": 3.0},
        {"ticker": "B", "score_x": 2.0},
        {"ticker": "C", "score_x": 1.0},
    ]
    picked = select_entries(
        rows=rows, sort_by_column="score_x", slots=5, exclude_tickers={"A"}
    )
    assert [r["ticker"] for r in picked] == ["B", "C"]


def test_select_entries_stable_for_ties_keeps_input_order() -> None:
    rows = [
        {"ticker": "A", "score_x": 1.0},
        {"ticker": "B", "score_x": 1.0},
        {"ticker": "C", "score_x": 1.0},
    ]
    picked = select_entries(
        rows=rows, sort_by_column="score_x", slots=3, exclude_tickers=set()
    )
    assert [r["ticker"] for r in picked] == ["A", "B", "C"]


def test_select_entries_no_sort_column_keeps_order() -> None:
    rows = [{"ticker": "A"}, {"ticker": "B"}]
    picked = select_entries(
        rows=rows, sort_by_column=None, slots=5, exclude_tickers=set()
    )
    assert [r["ticker"] for r in picked] == ["A", "B"]


def test_select_entries_no_slots_or_empty_returns_empty() -> None:
    rows = [{"ticker": "A", "score_x": 1.0}]
    assert (
        select_entries(
            rows=rows, sort_by_column="score_x", slots=0, exclude_tickers=set()
        )
        == []
    )
    assert (
        select_entries(
            rows=[], sort_by_column="score_x", slots=5, exclude_tickers=set()
        )
        == []
    )
