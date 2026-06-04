"""``cutoff_date`` 이후 데이터를 base에 노출하지 않는 데코레이터 DataSource.

필터 노드 look-ahead 부재 회귀 검증의 인프라
(.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md).
같은 reference_time ``t``에서 (1) 전체 base, (2) ``CutoffDataSource(base, t)``로
두 번 실행해 결과가 동일하면 그 노드·그 시점에 미래 데이터를 본 흔적이 없다.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .base import DataSource

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]


class CutoffDataSource(DataSource):
    """``base`` DataSource를 감싸고 ``cutoff_date`` 초과 데이터를 차단."""

    def __init__(self, base: DataSource, cutoff_date: date):
        self._base = base
        self._cutoff_date = cutoff_date

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)
        return self._base.get_ohlcv(tickers, start, clipped_end)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        return self._base.get_investor_net_buy(tickers, start, clipped_end)

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_ticker_names(tickers)

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_market_cap_size(tickers)

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_industry(tickers)

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listed_shares(tickers)

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listing_dates(tickers)

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return self._base.get_all_tickers(include_kosdaq, reference_date)

    def get_business_days(self, start: date, end: date) -> list[date]:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return []
        return self._base.get_business_days(start, clipped_end)
