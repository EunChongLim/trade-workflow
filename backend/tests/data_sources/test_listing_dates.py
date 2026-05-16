"""DataSource.get_listing_dates — concrete 기본 구현 (early date부터 get_ohlcv
첫 거래일을 IPO 근사). 추상 메서드가 아니므로 모든 어댑터가 get_ohlcv만 구현하면
자동으로 동작 (Template Method, deep module)."""

from __future__ import annotations

from datetime import date

import pandas as pd

from swing_trader.data_sources.base import DataSource

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]


class _OhlcvOnlyDataSource(DataSource):
    """get_ohlcv만 의미 있게 구현 — 나머지 추상 메서드는 no-op.

    get_listing_dates는 base의 concrete 기본 구현을 그대로 사용한다.
    """

    def __init__(self, history: dict[str, list[str]]):
        # ticker -> 거래일 ISO 문자열 리스트 (오름차순일 필요 없음)
        self._history = history
        self.ohlcv_calls: list[tuple[list[str], date, date]] = []

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        raise NotImplementedError

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.ohlcv_calls.append((list(tickers), start, end))
        rows = []
        for t in tickers:
            for d in self._history.get(t, []):
                dd = date.fromisoformat(d)
                if start <= dd <= end:
                    rows.append(
                        {
                            "ticker": t,
                            "date": pd.Timestamp(dd),
                            "open": 1.0,
                            "high": 1.0,
                            "low": 1.0,
                            "close": 1.0,
                            "volume": 0,
                        }
                    )
        return pd.DataFrame(rows, columns=_OHLCV_COLUMNS)

    def get_investor_net_buy(self, tickers, start, end):
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):
        raise NotImplementedError

    def get_ticker_names(self, tickers):
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):
        raise NotImplementedError

    def get_business_days(self, start, end):
        raise NotImplementedError


def test_get_listing_dates_returns_earliest_ohlcv_day_per_ticker():
    ds = _OhlcvOnlyDataSource(
        {
            "005930": ["1996-05-31", "1996-06-03", "2020-01-02"],
            "000660": ["2005-07-15", "2010-03-01"],
        }
    )

    out = ds.get_listing_dates(["005930", "000660"], reference_date=date(2026, 5, 16))

    assert list(out.columns) == ["ticker", "listing_date"]
    by_ticker = dict(zip(out["ticker"], out["listing_date"]))
    assert by_ticker["005930"] == date(1996, 5, 31)
    assert by_ticker["000660"] == date(2005, 7, 15)


def test_ticker_without_history_is_omitted():
    ds = _OhlcvOnlyDataSource({"005930": ["2001-01-02"]})

    out = ds.get_listing_dates(["005930", "NOPE"], reference_date=date(2026, 5, 16))

    assert list(out["ticker"]) == ["005930"]


def test_empty_tickers_returns_empty_frame_with_columns():
    ds = _OhlcvOnlyDataSource({})

    out = ds.get_listing_dates([], reference_date=date(2026, 5, 16))

    assert len(out) == 0
    assert list(out.columns) == ["ticker", "listing_date"]


def test_reference_date_bounds_ohlcv_end_for_look_ahead_safety():
    ds = _OhlcvOnlyDataSource({"005930": ["1996-05-31"]})

    ds.get_listing_dates(["005930"], reference_date=date(2010, 1, 1))

    # OHLCV 조회 상한이 reference_date여야 미래 데이터를 보지 않음
    assert ds.ohlcv_calls[-1][2] == date(2010, 1, 1)
