from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.base import DataSource


def test_data_source_is_abstract():
    with pytest.raises(TypeError):
        DataSource()  # type: ignore[abstract]


def test_incomplete_subclass_cannot_be_instantiated():
    class OnlyKospi(DataSource):
        def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
            return pd.DataFrame()

    # get_ohlcv 미구현
    with pytest.raises(TypeError):
        OnlyKospi()


def test_complete_subclass_can_be_instantiated_and_called():
    class FakeDS(DataSource):
        def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

        def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
            return pd.DataFrame(
                [
                    {
                        "ticker": t,
                        "date": start,
                        "open": 1.0,
                        "high": 1.0,
                        "low": 1.0,
                        "close": 1.0,
                        "volume": 0,
                    }
                    for t in tickers
                ]
            )

        def get_investor_net_buy(
            self, tickers: list[str], start: date, end: date
        ) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_market_cap(
            self, tickers: list[str], reference_date: date | None = None
        ) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_all_tickers(
            self, include_kosdaq: bool, reference_date: date | None = None
        ) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_business_days(self, start: date, end: date) -> list[date]:
            return [start, end]

    ds = FakeDS()
    kospi = ds.get_kospi200()
    assert list(kospi["ticker"]) == ["005930"]

    ohlcv = ds.get_ohlcv(["005930", "000660"], date(2026, 5, 1), date(2026, 5, 1))
    assert set(ohlcv["ticker"]) == {"005930", "000660"}
    assert set(ohlcv.columns) >= {"ticker", "date", "open", "high", "low", "close", "volume"}

    bdays = ds.get_business_days(date(2026, 5, 1), date(2026, 5, 31))
    assert bdays == [date(2026, 5, 1), date(2026, 5, 31)]


def test_incomplete_subclass_without_business_days_cannot_be_instantiated():
    class MissingBusinessDays(DataSource):
        def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
            return pd.DataFrame()

        def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
            return pd.DataFrame()

        def get_investor_net_buy(
            self, tickers: list[str], start: date, end: date
        ) -> pd.DataFrame:
            return pd.DataFrame()

        def get_market_cap(
            self, tickers: list[str], reference_date: date | None = None
        ) -> pd.DataFrame:
            return pd.DataFrame()

        def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
            return pd.DataFrame()

        def get_all_tickers(
            self, include_kosdaq: bool, reference_date: date | None = None
        ) -> pd.DataFrame:
            return pd.DataFrame()

    # get_business_days 미구현
    with pytest.raises(TypeError):
        MissingBusinessDays()
