"""CutoffDataSource — reference_time 이후 데이터를 base에 노출하지 않는 데코레이터.

필터 노드 look-ahead 부재 회귀 검증의 인프라
(.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md).
"""

from datetime import date

import pandas as pd

from swing_trader.data_sources import DataSource
from swing_trader.data_sources.cutoff import CutoffDataSource


class _FakeDataSource(DataSource):
    """결과 페이로드를 생성자에서 받아 그대로 응답하는 fake. 호출 인자 기록 가능."""

    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        investor: pd.DataFrame | None = None,
        listed_shares: dict[str, int] | None = None,
        ticker_names: pd.DataFrame | None = None,
        market_cap_size: pd.DataFrame | None = None,
        listing_dates: pd.DataFrame | None = None,
        all_tickers: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
    ):
        self._ohlcv = ohlcv
        self._investor = investor
        self._listed_shares = listed_shares
        self._ticker_names = ticker_names
        self._market_cap_size = market_cap_size
        self._listing_dates = listing_dates
        self._all_tickers = all_tickers
        self._business_days = business_days
        self.calls: list[tuple] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.calls.append(("get_ohlcv", tuple(tickers), start, end))
        if self._ohlcv is None:
            raise NotImplementedError
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask]

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        self.calls.append(("get_investor_net_buy", tuple(tickers), start, end))
        if self._investor is None:
            raise NotImplementedError
        df = self._investor[self._investor["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask]

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_listed_shares", tuple(tickers)))
        if self._listed_shares is None:
            raise NotImplementedError
        return pd.DataFrame(
            [
                {"ticker": t, "listed_shares": self._listed_shares[t]}
                for t in tickers
                if t in self._listed_shares
            ],
            columns=["ticker", "listed_shares"],
        )

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_ticker_names", tuple(tickers)))
        if self._ticker_names is None:
            raise NotImplementedError
        return self._ticker_names[self._ticker_names["ticker"].isin(tickers)].copy()

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_market_cap_size", tuple(tickers)))
        if self._market_cap_size is None:
            raise NotImplementedError
        return self._market_cap_size[
            self._market_cap_size["ticker"].isin(tickers)
        ].copy()

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_listing_dates", tuple(tickers)))
        if self._listing_dates is None:
            raise NotImplementedError
        return self._listing_dates[self._listing_dates["ticker"].isin(tickers)].copy()

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        self.calls.append(("get_all_tickers", include_kosdaq, reference_date))
        if self._all_tickers is None:
            raise NotImplementedError
        return self._all_tickers.copy()

    def get_business_days(self, start: date, end: date) -> list[date]:
        self.calls.append(("get_business_days", start, end))
        if self._business_days is None:
            raise NotImplementedError
        return [d for d in self._business_days if start <= d <= end]


def _make_ohlcv_range(ticker: str, dates: list[date]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": 100.0,
                "high": 110.0,
                "low": 90.0,
                "close": 105.0,
                "volume": 1000,
            }
            for d in dates
        ]
    )


def _make_investor_range(ticker: str, dates: list[date]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "foreign_net_buy": 1_000_000,
                "institution_net_buy": 500_000,
            }
            for d in dates
        ]
    )


# ─────────────────────────────────────────────────────────────────────
# Tracer bullet — get_ohlcv end clip
# ─────────────────────────────────────────────────────────────────────


def test_get_ohlcv_clips_end_at_cutoff():
    """end > cutoff면 결과에 cutoff 초과 데이터가 포함되지 않는다."""
    all_dates = [
        date(2022, 3, d) for d in range(10, 21)
    ]  # 2022-03-10 ~ 2022-03-20
    base = _FakeDataSource(ohlcv=_make_ohlcv_range("005930", all_dates))
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    result = cutoff.get_ohlcv(
        ["005930"], start=date(2022, 3, 10), end=date(2022, 3, 20)
    )

    max_date = result["date"].max().date()
    assert max_date == date(2022, 3, 15), f"expected ≤ 2022-03-15, got {max_date}"


def test_get_ohlcv_passes_through_when_end_within_cutoff():
    """end ≤ cutoff면 wrapper가 범위를 변경하지 않고 그대로 통과시킨다."""
    all_dates = [date(2022, 3, d) for d in range(10, 16)]  # 2022-03-10 ~ 2022-03-15
    base = _FakeDataSource(ohlcv=_make_ohlcv_range("005930", all_dates))
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 20))

    result = cutoff.get_ohlcv(
        ["005930"], start=date(2022, 3, 10), end=date(2022, 3, 15)
    )

    assert len(result) == 6
    assert result["date"].min().date() == date(2022, 3, 10)
    assert result["date"].max().date() == date(2022, 3, 15)


def test_get_ohlcv_returns_empty_when_start_after_cutoff():
    """clip 후 start > end면 wrapper가 base를 부르지 않고 빈 DataFrame을 반환."""
    all_dates = [date(2022, 3, d) for d in range(10, 21)]
    base = _FakeDataSource(ohlcv=_make_ohlcv_range("005930", all_dates))
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    result = cutoff.get_ohlcv(
        ["005930"], start=date(2022, 3, 20), end=date(2022, 3, 25)
    )

    assert len(result) == 0
    assert list(result.columns) == [
        "ticker",
        "date",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    assert not any(c[0] == "get_ohlcv" for c in base.calls)


# ─────────────────────────────────────────────────────────────────────
# 시점 의존 메서드 — 같은 clip 동작
# ─────────────────────────────────────────────────────────────────────


def test_get_investor_net_buy_clips_end_at_cutoff():
    """get_investor_net_buy도 end > cutoff면 cutoff로 clip된다."""
    all_dates = [date(2022, 3, d) for d in range(10, 21)]
    base = _FakeDataSource(investor=_make_investor_range("005930", all_dates))
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    result = cutoff.get_investor_net_buy(
        ["005930"], start=date(2022, 3, 10), end=date(2022, 3, 20)
    )

    max_date = result["date"].max().date()
    assert max_date == date(2022, 3, 15)


def test_get_business_days_clips_end_at_cutoff():
    """get_business_days도 end > cutoff면 cutoff까지로 자른다 (list[date] 반환)."""
    all_days = [date(2022, 3, d) for d in range(10, 21)]
    base = _FakeDataSource(business_days=all_days)
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    result = cutoff.get_business_days(start=date(2022, 3, 10), end=date(2022, 3, 20))

    assert result == [date(2022, 3, d) for d in range(10, 16)]


def test_get_business_days_returns_empty_when_start_after_cutoff():
    """start > cutoff면 빈 list — base 호출 없음."""
    base = _FakeDataSource(business_days=[date(2022, 3, d) for d in range(10, 21)])
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    result = cutoff.get_business_days(start=date(2022, 3, 20), end=date(2022, 3, 25))

    assert result == []
    assert not any(c[0] == "get_business_days" for c in base.calls)


# ─────────────────────────────────────────────────────────────────────
# .mst 시점-무관 메타 메서드 — passthrough
# ─────────────────────────────────────────────────────────────────────


def test_metadata_methods_passthrough():
    """시점-무관 메타 5개는 cutoff 무관 base 결과를 그대로 반환.

    `.mst` 기반 시점-무관 메서드들은 ADR 0004에서 문서화·수용된 한계이고
    본 wrapper의 검증 모델 범위 밖이라 passthrough가 맞다.
    """
    names = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    sizes = pd.DataFrame([{"ticker": "005930", "cap_size": "large"}])
    listings = pd.DataFrame(
        [{"ticker": "005930", "listing_date": date(2010, 1, 1)}]
    )
    all_t = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    base = _FakeDataSource(
        ticker_names=names,
        market_cap_size=sizes,
        listing_dates=listings,
        listed_shares={"005930": 5_900_000_000},
        all_tickers=all_t,
    )
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    pd.testing.assert_frame_equal(
        cutoff.get_ticker_names(["005930"]).reset_index(drop=True),
        names.reset_index(drop=True),
    )
    pd.testing.assert_frame_equal(
        cutoff.get_market_cap_size(["005930"]).reset_index(drop=True),
        sizes.reset_index(drop=True),
    )
    pd.testing.assert_frame_equal(
        cutoff.get_listing_dates(["005930"]).reset_index(drop=True),
        listings.reset_index(drop=True),
    )
    pd.testing.assert_frame_equal(
        cutoff.get_listed_shares(["005930"]).reset_index(drop=True),
        pd.DataFrame([{"ticker": "005930", "listed_shares": 5_900_000_000}]),
    )
    pd.testing.assert_frame_equal(
        cutoff.get_all_tickers(include_kosdaq=True).reset_index(drop=True),
        all_t.reset_index(drop=True),
    )


# ─────────────────────────────────────────────────────────────────────
# get_market_cap — Template Method 자동 동작 (deep module 핵심)
# ─────────────────────────────────────────────────────────────────────


def test_get_market_cap_uses_clipped_ohlcv_via_template_method():
    """``get_market_cap``은 베이스 Template Method가 ``self.get_ohlcv``를 부르므로,
    wrapper에서 override 없이도 clip된 OHLCV가 자동으로 시총 계산에 쓰인다.
    """
    ohlcv = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp(date(2022, 3, 14)),
                "open": 100.0,
                "high": 100.0,
                "low": 100.0,
                "close": 100.0,
                "volume": 1000,
            },
            {
                "ticker": "005930",
                "date": pd.Timestamp(date(2022, 3, 20)),
                "open": 200.0,
                "high": 200.0,
                "low": 200.0,
                "close": 200.0,
                "volume": 1000,
            },
        ]
    )
    base = _FakeDataSource(ohlcv=ohlcv, listed_shares={"005930": 1_000_000})
    cutoff = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    # ref가 cutoff 이후 — clip이 자동 적용되면 마지막 가격은 03-14 close=100,
    # clip이 누락되면 03-20 close=200.
    result = cutoff.get_market_cap(["005930"], reference_date=date(2022, 3, 25))

    assert len(result) == 1
    assert result.iloc[0]["market_cap"] == 100 * 1_000_000
