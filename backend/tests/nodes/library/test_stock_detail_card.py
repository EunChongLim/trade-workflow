"""StockDetailCardOutputNode 테스트.

CandleChart과 동일 패턴: 다중 ticker 입력을 passthrough하고 행별 ``card`` nested
dict 컬럼을 부착. card는 metric 묶음별 하위 dict (price/fundamental/indicators,
그리고 opt-in인 demand). 백엔드 run()에서 일괄 계산.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.stock_detail_card import (
    StockDetailCardOutputNode,
    StockDetailCardParams,
)


class _FakeDataSource(DataSource):
    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
        market_cap: pd.DataFrame | None = None,
        investor: pd.DataFrame | None = None,
    ):
        self._ohlcv = ohlcv if ohlcv is not None else pd.DataFrame()
        self._business_days = business_days or []
        self._market_cap = market_cap
        self._investor = investor
        self.investor_calls: list[tuple[list[str], date, date]] = []

    def get_ohlcv(self, tickers, start, end):
        if len(self._ohlcv) == 0:
            return self._ohlcv
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(self, tickers, start, end):
        self.investor_calls.append((list(tickers), start, end))
        if self._investor is None:
            raise NotImplementedError
        df = self._investor[self._investor["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_market_cap(self, tickers, reference_date=None):
        if self._market_cap is None:
            raise NotImplementedError
        return self._market_cap[self._market_cap["ticker"].isin(tickers)].copy()

    def get_ticker_names(self, tickers):
        raise NotImplementedError

    def get_market_cap_size(self, tickers):
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):
        raise NotImplementedError

    def get_business_days(self, start, end):
        return [d for d in self._business_days if start <= d <= end]


def _ohlcv(ticker: str, dates: list[str], closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": c,
                "high": c + 5,
                "low": c - 5,
                "close": c,
                "volume": 1000 + i,
            }
            for i, (d, c) in enumerate(zip(dates, closes))
        ]
    )


def test_passthrough_columns_and_adds_price_card_per_ticker():
    dates = ["2026-05-12", "2026-05-13", "2026-05-14", "2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = pd.concat(
        [
            _ohlcv("005930", dates, [100, 110, 120, 130, 140]),
            _ohlcv("000660", dates, [200, 190, 180, 170, 160]),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자", "score_x": 1.5},
            {"ticker": "000660", "name": "SK하이닉스", "score_x": 0.9},
        ]
    )
    node = StockDetailCardOutputNode(StockDetailCardParams(metrics=["price"]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)

    # 입력 컬럼 보존 + card 추가
    assert {"ticker", "name", "score_x", "card"}.issubset(out.columns)
    samsung = out[out["ticker"] == "005930"].iloc[0]["card"]
    assert "price" in samsung
    p = samsung["price"]
    assert p["price"] == pytest.approx(140.0)
    # 등락률: (140 - 130) / 130 * 100
    assert p["change_pct"] == pytest.approx((140 - 130) / 130 * 100)
    assert p["week52_high"] == pytest.approx(145.0)  # max high = 140 + 5
    assert p["week52_low"] == pytest.approx(95.0)  # min low = 100 - 5

    hynix = out[out["ticker"] == "000660"].iloc[0]["card"]
    assert hynix["price"]["price"] == pytest.approx(160.0)
    assert hynix["price"]["change_pct"] == pytest.approx((160 - 170) / 170 * 100)


def test_fundamental_group_has_market_cap_and_last_volume():
    dates = ["2026-05-14", "2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = _ohlcv("005930", dates, [120, 130, 140])  # volume = 1000,1001,1002
    mcap = pd.DataFrame([{"ticker": "005930", "market_cap": 500_000_000_000}])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays, market_cap=mcap)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = StockDetailCardOutputNode(StockDetailCardParams(metrics=["fundamental"]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)
    f = out.iloc[0]["card"]["fundamental"]
    assert f["market_cap"] == 500_000_000_000
    assert f["volume"] == 1002
    # price 묶음은 요청 안 했으므로 없음
    assert "price" not in out.iloc[0]["card"]


def test_indicators_group_has_rsi_and_moving_averages():
    dates = [f"2026-05-{d:02d}" for d in (8, 11, 12, 13, 14)]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = _ohlcv("005930", dates, [100, 110, 105, 115, 120])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = StockDetailCardOutputNode(
        StockDetailCardParams(
            metrics=["indicators"], rsi_period=3, ma_periods=[2, 3]
        )
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 14))

    out = node.run([df_in], ctx)
    ind = out.iloc[0]["card"]["indicators"]
    # deltas=[10,-5,10,5], tail3=[-5,10,5] → gain=5, loss=5/3 → rs=3 → rsi=75
    assert ind["rsi"] == pytest.approx(75.0)
    assert ind["ma_2"] == pytest.approx((115 + 120) / 2)
    assert ind["ma_3"] == pytest.approx((105 + 115 + 120) / 3)


def test_indicators_insufficient_data_yields_none():
    dates = ["2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = _ohlcv("005930", dates, [100, 110])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = StockDetailCardOutputNode(
        StockDetailCardParams(metrics=["indicators"], rsi_period=14, ma_periods=[60])
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)
    ind = out.iloc[0]["card"]["indicators"]
    assert ind["rsi"] is None
    assert ind["ma_60"] is None


def test_default_metrics_exclude_demand_and_skip_investor_fetch():
    dates = ["2026-05-14", "2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = _ohlcv("005930", dates, [120, 130, 140])
    mcap = pd.DataFrame([{"ticker": "005930", "market_cap": 1}])
    # investor=None → get_investor_net_buy 호출되면 NotImplementedError로 실패
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays, market_cap=mcap)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = StockDetailCardOutputNode(StockDetailCardParams())  # 기본 metrics
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)

    card = out.iloc[0]["card"]
    assert set(card.keys()) == {"price", "fundamental", "indicators"}
    assert "demand" not in card
    assert ds.investor_calls == []  # KRX 인증 게이트 회피 — 기본은 수급 미조회


def test_demand_opt_in_sums_foreign_and_institution_net_buy():
    dates = ["2026-05-13", "2026-05-14", "2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = _ohlcv("005930", dates, [110, 120, 130, 140])
    investor = pd.DataFrame(
        [
            {"ticker": "005930", "date": pd.Timestamp(d), "foreign_net_buy": fb,
             "institution_net_buy": ib}
            for d, fb, ib in zip(
                dates, [100, -50, 200, 30], [10, 20, -5, 15]
            )
        ]
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=bdays, investor=investor
    )

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = StockDetailCardOutputNode(
        StockDetailCardParams(metrics=["demand"], demand_period_days=3)
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)
    d = out.iloc[0]["card"]["demand"]
    # 최근 3영업일 (5/14,5/15,5/16): foreign -50+200+30=180, inst 20-5+15=30
    assert d["foreign_net_buy"] == 180
    assert d["institution_net_buy"] == 30
    assert ds.investor_calls  # 수급 요청됨


def test_empty_input_returns_empty_with_card_column():
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=[])
    df_in = pd.DataFrame(columns=["ticker", "name"])
    node = StockDetailCardOutputNode(StockDetailCardParams())
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert "card" in out.columns


def test_unknown_metric_group_rejected():
    with pytest.raises(Exception):
        StockDetailCardParams(metrics=["price", "bogus"])
    with pytest.raises(Exception):
        StockDetailCardParams(metrics=[])


def test_default_metrics_are_price_fundamental_indicators():
    assert StockDetailCardParams().metrics == ["price", "fundamental", "indicators"]


def test_registered_in_library():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    assert StockDetailCardOutputNode in ALL_LIBRARY_NODES


def test_cancels_mid_ticker_loop_via_unified_sink_channel():
    """ticker 루프가 sink의 cancel_event로 중단된다 (context.cancel_event
    미설정 — 단일 채널 통일 검증)."""
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cancel = threading.Event()
    dates = ["2026-05-12", "2026-05-13", "2026-05-14", "2026-05-15", "2026-05-16"]
    bdays = [date.fromisoformat(d) for d in dates]
    ohlcv = pd.concat(
        [
            _ohlcv("005930", dates, [100, 110, 120, 130, 140]),
            _ohlcv("000660", dates, [200, 190, 180, 170, 160]),
        ],
        ignore_index=True,
    )

    class _CancellingDS(_FakeDataSource):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.ohlcv_calls = 0

        def get_ohlcv(self, tickers, start, end):
            self.ohlcv_calls += 1
            cancel.set()
            return super().get_ohlcv(tickers, start, end)

    ds = _CancellingDS(ohlcv=ohlcv, business_days=bdays)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성"},
            {"ticker": "000660", "name": "하이닉스"},
        ]
    )
    node = StockDetailCardOutputNode(StockDetailCardParams(metrics=["price"]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    prev = set_sink("sd", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(
            PipelineCancelledError, match="stock_detail_card ticker="
        ):
            node.run([df_in], ctx)
    finally:
        restore_sink(prev)

    assert ds.ohlcv_calls == 1  # 첫 ticker만 fetch 후 중단


def test_metadata():
    assert StockDetailCardOutputNode.type_name == "stock_detail_card"
    assert StockDetailCardOutputNode.category == NodeCategory.OUTPUT
    assert StockDetailCardOutputNode.display_name


def test_list_defaults_are_visible_in_json_schema():
    """기본값이 프론트 화면에 보여야 한다 (감사 F-8 — candle_chart와 같은 사유)."""
    props = StockDetailCardParams.model_json_schema()["properties"]
    assert props["metrics"]["default"] == ["price", "fundamental", "indicators"]
    assert props["ma_periods"]["default"] == [5, 20, 60]
