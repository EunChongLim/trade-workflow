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
    decide_qty,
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


# ----- 슬라이스 5: 추세 이탈 청산 (ADR 0008) -----


def test_decide_exit_ma_break_when_close_below_ma() -> None:
    # 종가(95)가 20MA(97) 아래 → 추세 이탈 청산, 체결=종가
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=94.0, close=95.0),
        days_held=5,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        ma_break_price=97.0,
    )
    assert intent == ExitIntent(reason="ma_break", price_policy="close")


def test_decide_exit_no_ma_break_when_close_at_or_above_ma() -> None:
    # 종가(98)가 20MA(97) 이상 → 추세 유지, 청산 없음
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=96.0, close=98.0),
        days_held=5,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        ma_break_price=97.0,
    )
    assert intent is None


def test_decide_exit_volatility_exit_at_threshold() -> None:
    # 변동성 비율(2.0)이 임계(2.0) 이상 → 변동성 이탈 청산, 체결=종가
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=99.0, close=100.5),
        days_held=5,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        vol_ratio=2.0,
        vol_exit_ratio=2.0,
    )
    assert intent == ExitIntent(reason="volatility_exit", price_policy="close")


def test_decide_exit_volatility_priority_over_ma_break() -> None:
    # 변동성 이탈 + 20일선 이탈 동시 → 변동성(조기 위험)이 우선
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=100.0, high=101.0, low=94.0, close=95.0),
        days_held=5,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        ma_break_price=97.0,
        vol_ratio=2.5,
        vol_exit_ratio=2.0,
    )
    assert intent == ExitIntent(reason="volatility_exit", price_policy="close")


def test_decide_exit_disaster_gap_down_at_open() -> None:
    # 시가(88)가 재앙선(90=진입가 -10%)을 갭 관통 → disaster_stop, 체결=open
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=88.0, high=92.0, low=85.0, close=90.0),
        days_held=1,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        disaster_stop_pct=0.10,
    )
    assert intent == ExitIntent(reason="disaster_stop", price_policy="open")


def test_decide_exit_disaster_intraday_at_threshold() -> None:
    # 장중 저가(89)가 재앙선(90) 터치 → disaster_stop, 체결=disaster_stop(임계가)
    intent = decide_exit(
        entry_price=100.0,
        bar=Bar(open=95.0, high=96.0, low=89.0, close=92.0),
        days_held=1,
        stop_loss_pct=None,
        take_profit_pct=None,
        hold_days=None,
        disaster_stop_pct=0.10,
    )
    assert intent == ExitIntent(
        reason="disaster_stop", price_policy="disaster_stop"
    )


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


# ----- decide_qty (ADR 0005 sizing) -----

def test_decide_qty_equal_split_by_max_positions() -> None:
    # equity 1,000,000 / max_positions 5 = 200,000 할당; 단가 10,000 (수수료 0) → 20주
    assert decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0,
    ) == 20


def test_decide_qty_cash_constraint_caps_budget() -> None:
    # 할당 200,000인데 가용 현금 50,000만 있음 → budget=50,000, 단가 10,000 → 5주
    assert decide_qty(
        equity=1_000_000.0, cash=50_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0,
    ) == 5


def test_decide_qty_commission_inflates_unit_price() -> None:
    # 단가 10,000 * (1 + 0.001 수수료) = 10,010 → budget 200,000 // 10,010 = 19주 (수수료 마진으로 1주 덜)
    assert decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.001,
    ) == 19


def test_decide_qty_zero_when_unit_price_exceeds_budget() -> None:
    # 종목당 할당 < 1주 단가 → 0주 (현금 부족 또는 단가 너무 높음)
    assert decide_qty(
        equity=100_000.0, cash=100_000.0, entry_price=500_000.0,
        max_positions=5, commission_pct=0.0,
    ) == 0


def test_decide_qty_zero_entry_price_returns_zero() -> None:
    # 가격 0 (잘못된 입력 방어) → 0주
    assert decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=0.0,
        max_positions=5, commission_pct=0.0,
    ) == 0


def test_decide_qty_applies_size_multiplier() -> None:
    # 균등 할당 200,000에 비중 배율 2.0 → 400,000; 단가 10,000 → 40주
    assert decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0, size_multiplier=2.0,
    ) == 40


def test_decide_qty_default_multiplier_is_unit() -> None:
    # size_multiplier 기본 1.0 = 기존 균등과 비트 동일 (후방호환 — 미배선 spec)
    assert decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0,
    ) == decide_qty(
        equity=1_000_000.0, cash=1_000_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0, size_multiplier=1.0,
    )


def test_decide_qty_multiplier_still_capped_by_cash() -> None:
    # 배율로 할당이 커도 가용 현금이 상한: 200,000*5=1,000,000인데 현금 50,000 → 5주
    assert decide_qty(
        equity=1_000_000.0, cash=50_000.0, entry_price=10_000.0,
        max_positions=5, commission_pct=0.0, size_multiplier=5.0,
    ) == 5

