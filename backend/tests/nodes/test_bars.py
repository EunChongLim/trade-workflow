"""봉 격자 (ADR 0014 후반부, S3b) — 엔진 시간 원자 BarKey와 세션 격자.

계약:
  - BarKey = (day, seq) 전순서 튜플. 일봉은 seq=0 하나.
  - 같은 봉 진입·청산 금지 가드(``bar <= entry_bar``)가 일봉의
    ``d <= entry_date``와 D에서 정확히 동치가 되는 것이 하위호환의 핵심.
  - 세션 격자는 봉 종료 시각(bar_close) 기준 — intraday.py의 ts 정의와 동일.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from swing_trader.nodes.bars import (
    BarKey,
    bar_close_times,
    bar_ts,
    session_bars,
)

_DAYS = [date(2026, 8, 20), date(2026, 8, 21)]


def test_daily_grid_is_one_bar_per_day():
    bars = session_bars(_DAYS, "D")
    assert bars == [BarKey(date(2026, 8, 20), 0), BarKey(date(2026, 8, 21), 0)]


def test_barkey_total_order_matches_date_order_for_daily():
    a, b = session_bars(_DAYS, "D")
    assert a < b
    # 같은 봉 비교 — 당일(같은 봉) 청산 금지 가드의 동치성
    assert not (a < a) and a <= a


def test_15m_grid_has_26_bars_ending_at_session_close():
    bars = session_bars([date(2026, 8, 21)], "15m")
    assert len(bars) == 26
    assert bars[0] == BarKey(date(2026, 8, 21), 0)
    assert bars[-1].seq == 25
    times = bar_close_times("15m")
    assert times[0] == datetime(2000, 1, 1, 9, 15).time()
    assert times[-1] == datetime(2000, 1, 1, 15, 30).time()


def test_60m_grid_clamps_last_bar_to_1530():
    times = bar_close_times("60m")
    assert [t.strftime("%H:%M") for t in times] == [
        "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "15:30",
    ]


def test_bar_ts_maps_seq_to_close_time():
    assert bar_ts(BarKey(date(2026, 8, 21), 0), "15m") == datetime(2026, 8, 21, 9, 15)
    assert bar_ts(BarKey(date(2026, 8, 21), 25), "15m") == datetime(2026, 8, 21, 15, 30)


def test_daily_bar_ts_is_session_close():
    # 일봉의 ts = 그날 세션 마감 — 분봉 ts 축과 같은 자로 비교 가능.
    assert bar_ts(BarKey(date(2026, 8, 21), 0), "D") == datetime(2026, 8, 21, 15, 30)


def test_multi_day_intraday_grid_orders_across_days():
    bars = session_bars(_DAYS, "15m")
    assert len(bars) == 52
    assert bars[25] == BarKey(date(2026, 8, 20), 25)
    assert bars[26] == BarKey(date(2026, 8, 21), 0)
    assert bars[25] < bars[26]


def test_unknown_timeframe_rejected():
    with pytest.raises(ValueError):
        session_bars(_DAYS, "3m")
