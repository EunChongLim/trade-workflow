"""분봉 순수 로직 (ADR 0014 전반부) — 라벨→ts 매핑·리샘플·확정 경계.

실측 근거 (2026-08-25, FHKST03010230 라이브 프로브, 005930·20260821):
  - 하루 첫 라벨 = ``090000`` → KIS 분봉 라벨은 **봉 시작 분**이다.
  - ``151900`` 다음 라벨이 곧바로 ``153000`` — 15:20~15:29 봉은 존재하지 않고
    ``153000`` 라벨 하나가 종가 동시호가 체결 전체를 담는다(직전 봉의 ~30배 V).

계약: ``ts`` = 봉 **종료** 시각(naive KST). "봉이 보인다 ⇔ ts ≤ cutoff"가
look-ahead의 유일한 술어다 (설계문서 §2-2).
  - 일반 라벨 HHMM00 → ts = 라벨 + 1분
  - ``153000``(종가 단일가) → ts = 15:30 (정규장 마지막 ts와 일치)
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from swing_trader.data_sources.intraday import (
    INTRADAY_TIMEFRAMES,
    label_to_ts,
    resample_intraday,
)
from swing_trader.data_sources.settle import KST, last_settled_intraday_ts

D = date(2026, 8, 21)


def _ts(h: int, m: int) -> datetime:
    return datetime(2026, 8, 21, h, m)


# ── 라벨 → ts (bar_close) ──────────────────────────────────────────────────


def test_regular_label_maps_to_next_minute():
    assert label_to_ts(D, "090000") == _ts(9, 1)
    assert label_to_ts(D, "151900") == _ts(15, 20)


def test_closing_auction_label_maps_to_1530():
    assert label_to_ts(D, "153000") == _ts(15, 30)


# ── 리샘플 (09:00 앵커, 동시호가 자연 병합, 결측 skip) ─────────────────────


def _bar(ts: datetime, o: float, h: float, lo: float, c: float, v: int) -> dict:
    return {
        "ticker": "005930", "ts": ts,
        "open": o, "high": h, "low": lo, "close": c, "volume": v,
    }


def test_resample_15m_aggregates_ohlcv():
    # 첫 버킷 (09:00, 09:15] = ts 09:01~09:15
    bars = [
        _bar(_ts(9, 1), 100, 105, 99, 104, 10),
        _bar(_ts(9, 2), 104, 108, 103, 107, 20),
        _bar(_ts(9, 15), 107, 110, 106, 109, 30),
        # 다음 버킷 (09:15, 09:30]
        _bar(_ts(9, 16), 109, 111, 108, 110, 40),
    ]
    out = resample_intraday(pd.DataFrame(bars), "15m")
    assert list(out.columns) == [
        "ticker", "ts", "open", "high", "low", "close", "volume"
    ]
    assert len(out) == 2
    b1 = out.iloc[0]
    assert b1["ts"] == _ts(9, 15)
    assert (b1["open"], b1["high"], b1["low"], b1["close"], b1["volume"]) == (
        100.0, 110.0, 99.0, 109.0, 60,
    )
    assert out.iloc[1]["ts"] == _ts(9, 30)


def test_resample_merges_closing_auction_into_last_bucket():
    bars = [
        _bar(_ts(15, 16), 200, 201, 199, 200, 10),  # (15:15, 15:30] 버킷
        _bar(_ts(15, 20), 200, 202, 200, 201, 20),  # 정규 연속체결 마지막
        _bar(_ts(15, 30), 203, 203, 203, 203, 999),  # 종가 동시호가
    ]
    out = resample_intraday(pd.DataFrame(bars), "15m")
    assert len(out) == 1
    b = out.iloc[0]
    assert b["ts"] == _ts(15, 30)
    assert b["close"] == 203.0  # 동시호가가 마지막 봉의 종가
    assert b["volume"] == 1029


def test_resample_skips_missing_buckets_without_fill():
    # VI·단축 세션 등으로 빈 버킷 — 없는 봉에 가격을 지어내지 않는다.
    bars = [
        _bar(_ts(9, 1), 100, 100, 100, 100, 1),
        _bar(_ts(10, 31), 110, 110, 110, 110, 1),  # (10:30, 10:45] 버킷
    ]
    out = resample_intraday(pd.DataFrame(bars), "15m")
    assert list(out["ts"]) == [_ts(9, 15), _ts(10, 45)]


def test_resample_60m_clamps_final_bucket_to_session_close():
    # 60m 격자의 마지막 버킷 (15:00, 16:00]은 세션 마감 15:30으로 clamp.
    bars = [_bar(_ts(15, 30), 203, 203, 203, 203, 999)]
    out = resample_intraday(pd.DataFrame(bars), "60m")
    assert list(out["ts"]) == [_ts(15, 30)]


def test_resample_1m_is_sorted_passthrough():
    bars = [
        _bar(_ts(9, 2), 104, 108, 103, 107, 20),
        _bar(_ts(9, 1), 100, 105, 99, 104, 10),
    ]
    out = resample_intraday(pd.DataFrame(bars), "1m")
    assert list(out["ts"]) == [_ts(9, 1), _ts(9, 2)]


def test_resample_rejects_unknown_timeframe():
    with pytest.raises(ValueError):
        resample_intraday(pd.DataFrame([_bar(_ts(9, 1), 1, 1, 1, 1, 1)]), "3m")
    assert "15m" in INTRADAY_TIMEFRAMES


def test_resample_multi_ticker_grouped_independently():
    bars = [
        _bar(_ts(9, 1), 100, 100, 100, 100, 1),
        {**_bar(_ts(9, 2), 50, 50, 50, 50, 2), "ticker": "000660"},
    ]
    out = resample_intraday(pd.DataFrame(bars), "15m")
    assert len(out) == 2
    assert set(out["ticker"]) == {"005930", "000660"}


# ── 분봉 확정 경계 — 16:00 KST 이후 그날 분봉 확정 ─────────────────────────


def test_intraday_settle_before_1600_is_previous_day_close():
    now = datetime(2026, 8, 21, 15, 0, tzinfo=KST)  # 장중
    assert last_settled_intraday_ts(now) == datetime(2026, 8, 20, 15, 30)


def test_intraday_settle_after_1600_is_today_close():
    now = datetime(2026, 8, 21, 16, 0, tzinfo=KST)
    assert last_settled_intraday_ts(now) == datetime(2026, 8, 21, 15, 30)
