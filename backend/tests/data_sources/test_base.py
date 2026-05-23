from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.base import DataSource


def test_data_source_is_abstract():
    with pytest.raises(TypeError):
        DataSource()  # type: ignore[abstract]


def test_incomplete_subclass_cannot_be_instantiated():
    class OnlyOhlcv(DataSource):
        def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
            return pd.DataFrame()

    # get_investor_net_buy 등 나머지 추상 메서드 미구현
    with pytest.raises(TypeError):
        OnlyOhlcv()


def test_complete_subclass_can_be_instantiated_and_called():
    class FakeDS(DataSource):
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

        def get_market_cap_size(
            self, tickers: list[str]
        ) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_all_tickers(
            self, include_kosdaq: bool, reference_date: date | None = None
        ) -> pd.DataFrame:  # pragma: no cover
            raise NotImplementedError

        def get_business_days(self, start: date, end: date) -> list[date]:
            return [start, end]

    ds = FakeDS()
    ohlcv = ds.get_ohlcv(["005930", "000660"], date(2026, 5, 1), date(2026, 5, 1))
    assert set(ohlcv["ticker"]) == {"005930", "000660"}
    assert set(ohlcv.columns) >= {"ticker", "date", "open", "high", "low", "close", "volume"}

    bdays = ds.get_business_days(date(2026, 5, 1), date(2026, 5, 31))
    assert bdays == [date(2026, 5, 1), date(2026, 5, 31)]


def test_incomplete_subclass_without_business_days_cannot_be_instantiated():
    class MissingBusinessDays(DataSource):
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

        def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
            return pd.DataFrame()

        def get_all_tickers(
            self, include_kosdaq: bool, reference_date: date | None = None
        ) -> pd.DataFrame:
            return pd.DataFrame()

    # get_business_days 미구현
    with pytest.raises(TypeError):
        MissingBusinessDays()


class _MarketCapDS(DataSource):
    """get_market_cap Template Method 검증용 — get_ohlcv·get_listed_shares만 제공."""

    def __init__(self, ohlcv: pd.DataFrame, shares: dict[str, int]):
        self._ohlcv = ohlcv
        self._shares = shares

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)]
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": t, "listed_shares": self._shares[t]}
                for t in tickers
                if t in self._shares
            ],
            columns=["ticker", "listed_shares"],
        )

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError


def test_get_market_cap_returns_adjusted_close_times_shares_at_reference_date():
    ohlcv = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp("2022-06-02"),
                "open": 68000.0,
                "high": 71000.0,
                "low": 67000.0,
                "close": 70000.0,
                "volume": 100,
            }
        ]
    )
    ds = _MarketCapDS(ohlcv, shares={"005930": 5_000_000_000})

    out = ds.get_market_cap(["005930"], date(2022, 6, 2))

    assert list(out["ticker"]) == ["005930"]
    assert out.iloc[0]["market_cap"] == 70000.0 * 5_000_000_000


def test_get_market_cap_uses_last_trading_day_on_or_before_reference_date():
    # 거래일 06-02·06-03, 기준일 06-05(주말) → 06-03 종가를 써야 한다
    ohlcv = pd.DataFrame(
        [
            {"ticker": "005930", "date": pd.Timestamp("2022-06-02"),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 68000.0, "volume": 1},
            {"ticker": "005930", "date": pd.Timestamp("2022-06-03"),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 71000.0, "volume": 1},
        ]
    )
    ds = _MarketCapDS(ohlcv, shares={"005930": 1_000_000})

    out = ds.get_market_cap(["005930"], date(2022, 6, 5))

    assert out.iloc[0]["market_cap"] == 71000.0 * 1_000_000


def test_get_market_cap_excludes_ticker_with_no_price_data():
    # 999999는 발행주식수는 있으나 기준일 OHLCV가 없음 → 결과에서 제외
    ohlcv = pd.DataFrame(
        [
            {"ticker": "005930", "date": pd.Timestamp("2022-06-02"),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 70000.0, "volume": 1},
        ]
    )
    ds = _MarketCapDS(ohlcv, shares={"005930": 1_000_000, "999999": 1_000_000})

    out = ds.get_market_cap(["005930", "999999"], date(2022, 6, 2))

    assert list(out["ticker"]) == ["005930"]


def test_get_market_cap_with_none_reference_date_uses_today():
    today = date.today()
    ohlcv = pd.DataFrame(
        [
            {"ticker": "005930", "date": pd.Timestamp(today),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 70000.0, "volume": 1},
        ]
    )
    ds = _MarketCapDS(ohlcv, shares={"005930": 1_000_000})

    out = ds.get_market_cap(["005930"], None)

    assert out.iloc[0]["market_cap"] == 70000.0 * 1_000_000
