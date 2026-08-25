"""CutoffDataSource — reference_time 이후 데이터를 base에 노출하지 않는 데코레이터.

필터 노드 look-ahead 부재 회귀 검증의 인프라
(.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md).
"""

from datetime import date, timedelta

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.data_sources.cutoff import CutoffDataSource

_INDEX_OHLCV_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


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
        index_ohlcv: dict[str, pd.DataFrame] | None = None,
        industry: pd.DataFrame | None = None,
    ):
        self._ohlcv = ohlcv
        self._investor = investor
        self._listed_shares = listed_shares
        self._ticker_names = ticker_names
        self._market_cap_size = market_cap_size
        self._listing_dates = listing_dates
        self._all_tickers = all_tickers
        self._business_days = business_days
        self._index_ohlcv = index_ohlcv
        self._industry = industry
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

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        self.calls.append(("get_index_ohlcv", index_code, start, end))
        if self._index_ohlcv is None:
            raise NotImplementedError
        df = self._index_ohlcv.get(
            index_code, pd.DataFrame(columns=_INDEX_OHLCV_COLUMNS)
        ).copy()
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        self.calls.append(("get_industry", tuple(tickers)))
        if self._industry is None:
            raise NotImplementedError
        return self._industry[self._industry["ticker"].isin(tickers)].copy()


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


# ─────────────────────────────────────────────────────────────────────
# get_index_ohlcv — 지수도 clip (F-2, `.scratch/feature-audit/backend-test.md`)
#
# 이걸 감싸지 않던 동안 `market_trend_filter`(시황 게이트)·`sector_trend_filter`·
# `sector_momentum_filter`·`relative_strength_score`·`regime_weight_score` 다섯은
# look-ahead 회귀 하네스에 **올릴 수조차 없었다** — 베이스의 NotImplementedError.
# 못 재는 자리가 하필 이 저장소가 데이터로 "가장 강력한 안전장치"라 입증한 계열이었다.
# ─────────────────────────────────────────────────────────────────────


def _make_index_ohlcv(dates: list[date], closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp(d),
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": 1000,
            }
            for d, c in zip(dates, closes)
        ]
    )


def _index_dates(n: int, until: date) -> list[date]:
    """`until`로 끝나는 연속 n일 (영업일 구분 없음 — 지수 계산 축만 필요)."""
    from datetime import timedelta as _td

    return [until - _td(days=n - 1 - i) for i in range(n)]


def test_get_index_ohlcv_clips_end_at_cutoff():
    """end > cutoff면 base 호출의 end가 cutoff로 잘리고 결과에도 초과분이 없다."""
    cutoff = date(2022, 3, 15)
    dates = _index_dates(10, date(2022, 3, 20))
    base = _FakeDataSource(
        index_ohlcv={"0001": _make_index_ohlcv(dates, [100.0 + i for i in range(10)])}
    )
    src = CutoffDataSource(base, cutoff_date=cutoff)

    out = src.get_index_ohlcv("0001", date(2022, 3, 11), date(2022, 3, 20))

    assert out["date"].max() == pd.Timestamp(cutoff)
    call = [c for c in base.calls if c[0] == "get_index_ohlcv"][-1]
    assert call[3] == cutoff  # base가 본 end


def test_get_index_ohlcv_passes_through_when_end_within_cutoff():
    """end ≤ cutoff면 인자를 그대로 위임 — 불필요한 축소 없음."""
    base = _FakeDataSource(
        index_ohlcv={"0001": _make_index_ohlcv(_index_dates(5, date(2022, 3, 10)), [1.0] * 5)}
    )
    src = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    src.get_index_ohlcv("0001", date(2022, 3, 6), date(2022, 3, 10))

    call = [c for c in base.calls if c[0] == "get_index_ohlcv"][-1]
    assert call[2:] == (date(2022, 3, 6), date(2022, 3, 10))


def test_get_index_ohlcv_returns_empty_with_columns_when_start_after_cutoff():
    """전 구간이 cutoff 밖이면 base를 부르지 않고 **컬럼 있는** 빈 프레임.

    ``get_ohlcv``와 같은 규약 — 컬럼 없는 프레임을 흘리면 호출 노드가
    `KeyError`로 죽는다(F-1과 같은 뿌리).
    """
    base = _FakeDataSource(index_ohlcv={})
    src = CutoffDataSource(base, cutoff_date=date(2022, 3, 15))

    out = src.get_index_ohlcv("0001", date(2022, 3, 16), date(2022, 3, 20))

    assert len(out) == 0
    assert list(out.columns) == _INDEX_OHLCV_COLUMNS
    assert [c for c in base.calls if c[0] == "get_index_ohlcv"] == []


# ─────────────────────────────────────────────────────────────────────
# "이제 잴 수 있다" — 지수 기반 노드 5개가 CutoffDataSource 아래에서 돈다
#
# 통합 매트릭스(tests/integration/test_filter_lookahead.py)는 실 KIS 호출이
# 필요해 여기서 돌리지 않는다. 대신 그 매트릭스가 하는 것과 **정확히 같은 호출
# 모양**(base ctx vs cutoff ctx)을 fake DataSource로 재현해, 예전이라면
# NotImplementedError로 끝났을 자리가 이제 값 비교까지 간다는 것을 못 박는다.
# ─────────────────────────────────────────────────────────────────────


def _index_node_source(cutoff: date):
    """지수·업종지수·종목 시세를 cutoff 이후까지 들고 있는 fake base.

    cutoff 이후 구간에 **추세를 뒤집는 값**을 심어 둔다 — wrapper가 clip을
    빼먹으면 base 결과와 cutoff 결과가 갈라져 매트릭스가 즉시 잡는다.
    """
    days = _index_dates(200, cutoff + timedelta(days=10))
    # cutoff까지 우상향, 이후 급락 — clip 누락 시 판정이 바뀌도록
    closes = [
        100.0 + i if d <= cutoff else 10.0 for i, d in enumerate(days)
    ]
    index_df = _make_index_ohlcv(days, closes)
    stock = pd.DataFrame(
        [
            {
                "ticker": "005930",
                "date": pd.Timestamp(d),
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": 1000,
            }
            for d, c in zip(days, closes)
        ]
    )
    return _FakeDataSource(
        ohlcv=stock,
        index_ohlcv={"0001": index_df, "013": index_df},
        industry=pd.DataFrame([{"ticker": "005930", "industry_code": "013"}]),
        all_tickers=pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}]),
    )


def _index_node_specs():
    from swing_trader.nodes.library import filters as F
    from swing_trader.nodes.library import scores as S

    return [
        (F.MarketTrendFilterNode, {}, None),
        (F.SectorTrendFilterNode, {}, None),
        (F.SectorMomentumFilterNode, {}, None),
        (S.RelativeStrengthScoreNode, {}, "score_rel_strength"),
        (S.RegimeWeightScoreNode, {}, "weight_regime"),
    ]


@pytest.mark.parametrize(
    "node_cls,params,score_column",
    _index_node_specs(),
    ids=lambda v: getattr(v, "type_name", None) or str(v),
)
def test_index_dependent_nodes_are_now_measurable_under_cutoff(
    node_cls, params, score_column
):
    """지수 기반 노드 5개 — base ctx / cutoff ctx 양쪽이 실행되고 결과가 일치한다.

    예전에는 cutoff ctx 쪽이 ``NotImplementedError``로 끝나 **검증불가**였다.
    """
    from swing_trader.nodes.base import ExecutionContext

    cutoff = date(2022, 3, 15)
    base = _index_node_source(cutoff)
    node = node_cls(node_cls.Params(**params))
    input_df = pd.DataFrame({"ticker": ["005930"]})

    out_full = node.run(
        [input_df], ExecutionContext(data_source=base, reference_time=cutoff)
    )
    out_cut = node.run(
        [input_df],
        ExecutionContext(
            data_source=CutoffDataSource(base, cutoff_date=cutoff),
            reference_time=cutoff,
        ),
    )

    if score_column is None:
        assert set(out_full["ticker"]) == set(out_cut["ticker"])
    else:
        pd.testing.assert_series_equal(
            out_full.set_index("ticker")[score_column],
            out_cut.set_index("ticker")[score_column],
        )


def test_cutoff_wrapper_actually_hides_future_index_bars():
    """하네스가 *잴 수 있다*는 주장의 근거 — cutoff가 실제로 미래 봉을 가린다.

    같은 base를 시점 t와 t+10으로 각각 감싸면 지수 마지막 종가가 달라야 한다.
    (달라지지 않으면 위 동등성 테스트는 아무것도 증명하지 못한다.)
    """
    cutoff = date(2022, 3, 15)
    base = _index_node_source(cutoff)
    window = (date(2021, 9, 1), cutoff + timedelta(days=10))

    at_cutoff = CutoffDataSource(base, cutoff_date=cutoff).get_index_ohlcv(
        "0001", *window
    )
    later = CutoffDataSource(
        base, cutoff_date=cutoff + timedelta(days=10)
    ).get_index_ohlcv("0001", *window)

    assert at_cutoff["date"].max() == pd.Timestamp(cutoff)
    assert later["date"].max() == pd.Timestamp(cutoff + timedelta(days=10))
    assert float(at_cutoff.iloc[-1]["close"]) != float(later.iloc[-1]["close"])


# ── 분봉 2중 clip (ADR 0014 §2-2) ───────────────────────────────────────────
#
# (1) 분봉: ts ≤ cutoff_ts — 부분봉·진행중 봉 절대 비노출.
# (2) 일봉(전 date 메서드): cutoff_ts가 장마감(15:30) 전이면 당일 일봉 비가시 —
#     15m 백테스트의 10:30 시점에 시황 게이트류 일봉 노드가 당일 종가를 보는
#     미래참조를 봉쇄. cutoff_ts 없는 기존(일봉 하네스) 경로는 동작 불변.

from datetime import datetime  # noqa: E402


class _FakeIntradaySource(_FakeDataSource):
    def __init__(self, intraday: pd.DataFrame, **kw):
        super().__init__(**kw)
        self._intraday = intraday

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        self.calls.append(("get_intraday_ohlcv", tuple(tickers), start, end, timeframe))
        df = self._intraday[self._intraday["ticker"].isin(tickers)]
        return df[(df["ts"] >= start) & (df["ts"] <= end)].reset_index(drop=True)


def _intraday_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ticker": "005930", "ts": datetime(2026, 8, 21, 10, 30),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1},
            {"ticker": "005930", "ts": datetime(2026, 8, 21, 10, 45),
             "open": 2.0, "high": 2.0, "low": 2.0, "close": 2.0, "volume": 1},
        ]
    )


def test_intraday_clip_hides_bars_after_cutoff_ts():
    cut = CutoffDataSource(
        _FakeIntradaySource(_intraday_df()),
        cutoff_date=date(2026, 8, 21),
        cutoff_ts=datetime(2026, 8, 21, 10, 30),
    )
    out = cut.get_intraday_ohlcv(
        ["005930"], datetime(2026, 8, 21, 9, 0), datetime(2026, 8, 21, 15, 30)
    )
    assert list(out["ts"]) == [datetime(2026, 8, 21, 10, 30)]


def test_intraday_start_beyond_cutoff_returns_empty_without_base_call():
    base = _FakeIntradaySource(_intraday_df())
    cut = CutoffDataSource(
        base, cutoff_date=date(2026, 8, 21),
        cutoff_ts=datetime(2026, 8, 21, 10, 30),
    )
    out = cut.get_intraday_ohlcv(
        ["005930"], datetime(2026, 8, 21, 11, 0), datetime(2026, 8, 21, 15, 30)
    )
    assert len(out) == 0
    assert base.calls == []


def test_intraday_clip_without_cutoff_ts_allows_whole_cutoff_date():
    # 기존 일봉 하네스(cutoff_date만) — 그날의 분봉 전체 가시 (하위호환).
    cut = CutoffDataSource(
        _FakeIntradaySource(_intraday_df()), cutoff_date=date(2026, 8, 21)
    )
    out = cut.get_intraday_ohlcv(
        ["005930"], datetime(2026, 8, 21, 9, 0), datetime(2026, 8, 21, 15, 30)
    )
    assert len(out) == 2


def _daily_base() -> _FakeDataSource:
    return _FakeDataSource(
        ohlcv=pd.DataFrame(
            [
                {"ticker": "005930", "date": "2026-08-20",
                 "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
                {"ticker": "005930", "date": "2026-08-21",
                 "open": 2, "high": 2, "low": 2, "close": 2, "volume": 2},
            ]
        )
    )


def test_daily_bars_hidden_while_session_open():
    # 10:30 시점 — 당일(8/21) 일봉은 아직 존재하지 않는 데이터다.
    cut = CutoffDataSource(
        _daily_base(), cutoff_date=date(2026, 8, 21),
        cutoff_ts=datetime(2026, 8, 21, 10, 30),
    )
    out = cut.get_ohlcv(["005930"], date(2026, 8, 1), date(2026, 8, 21))
    assert out["date"].max() == pd.Timestamp(date(2026, 8, 20))


def test_daily_bars_visible_from_session_close():
    cut = CutoffDataSource(
        _daily_base(), cutoff_date=date(2026, 8, 21),
        cutoff_ts=datetime(2026, 8, 21, 15, 30),
    )
    out = cut.get_ohlcv(["005930"], date(2026, 8, 1), date(2026, 8, 21))
    assert out["date"].max() == pd.Timestamp(date(2026, 8, 21))
