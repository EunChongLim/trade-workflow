"""SectorTrendFilterNode 테스트 — 종목이 속한 업종지수 60/120 정배열+우상향 (⑤).

종목 자체가 아니라 그 종목의 *업종지수*가 추세인지로 거른다. 업종 매핑은
get_industry(.mst), 업종지수 OHLCV는 get_index_ohlcv(MRKT_DIV="U") — 둘 다 fake.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import SectorTrendFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, index_ohlcv=None, industry=None):
        self._index_ohlcv = index_ohlcv or {}
        self._industry = industry or {}

    def get_ohlcv(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_industry(self, tickers):
        rows = [
            {"ticker": t, "industry_code": self._industry[t]}
            for t in tickers
            if t in self._industry
        ]
        return pd.DataFrame(rows, columns=["ticker", "industry_code"])

    def get_index_ohlcv(self, index_code, start, end):
        if index_code not in self._index_ohlcv:
            return pd.DataFrame(
                columns=["date", "open", "high", "low", "close", "volume"]
            )
        df = self._index_ohlcv[index_code].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()


def _index_frame(closes):
    return pd.DataFrame(
        [
            {"date": pd.Timestamp(d), "open": c, "high": c, "low": c, "close": c, "volume": 100000}
            for d, c in closes.items()
        ]
    )


def _input_df(tickers):
    return pd.DataFrame({"ticker": list(tickers)})


def test_metadata():
    assert SectorTrendFilterNode.category == NodeCategory.FILTER
    assert SectorTrendFilterNode.type_name == "sector_trend_filter"


def test_passes_only_trending_industry_members():
    dates = pd.bdate_range("2025-06-02", periods=140)
    up = _index_frame({d: 100.0 + i for i, d in enumerate(dates)})  # 정배열+우상향
    down = _index_frame({d: 240.0 - i for i, d in enumerate(dates)})  # 비정배열(하락)
    ds = _FakeDataSource(
        index_ohlcv={"0013": up, "0021": down},
        industry={"S1": "0013", "S2": "0013", "S3": "0021"},  # S4 업종 미상
    )
    ctx = ExecutionContext(data_source=ds, reference_time=dates[-1].date())
    out = SectorTrendFilterNode(
        SectorTrendFilterNode.Params(short=60, long=120)
    ).run([_input_df(["S1", "S2", "S3", "S4"])], ctx)
    # 0013(상승)만 추세 통과 / S3(0021 하락)·S4(미상) 탈락
    assert set(out["ticker"]) == {"S1", "S2"}
    # Filter 계약: 컬럼 보존
    assert list(out.columns) == ["ticker"]


def test_require_slope_false_skips_slope_data_need():
    # require_slope=False면 long개 데이터로 충분(slope_period 불요), 정배열만 본다.
    # 122일(long 120 + 여유)뿐 → require_slope=True면 140 필요해 탈락, False면 통과.
    dates = pd.bdate_range("2025-06-02", periods=122)
    up = _index_frame({d: 100.0 + i for i, d in enumerate(dates)})
    ds = _FakeDataSource(index_ohlcv={"0013": up}, industry={"S1": "0013"})
    ctx = ExecutionContext(data_source=ds, reference_time=dates[-1].date())

    on = SectorTrendFilterNode(
        SectorTrendFilterNode.Params(short=60, long=120, require_slope=True)
    ).run([_input_df(["S1"])], ctx)
    off = SectorTrendFilterNode(
        SectorTrendFilterNode.Params(short=60, long=120, require_slope=False)
    ).run([_input_df(["S1"])], ctx)

    assert len(on) == 0  # slope_period까지 데이터 부족 → 보수적 탈락
    assert set(off["ticker"]) == {"S1"}  # 정배열만 보고 통과


def test_unknown_industry_excluded():
    ds = _FakeDataSource(index_ohlcv={}, industry={})
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 12, 1))
    out = SectorTrendFilterNode(SectorTrendFilterNode.Params()).run(
        [_input_df(["X1", "X2"])], ctx
    )
    assert len(out) == 0  # 전부 업종 미상 → 탈락


def test_empty_input_returns_empty():
    ds = _FakeDataSource()
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 12, 1))
    out = SectorTrendFilterNode(SectorTrendFilterNode.Params()).run(
        [_input_df([])], ctx
    )
    assert len(out) == 0


def test_requires_data_source():
    node = SectorTrendFilterNode(SectorTrendFilterNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([_input_df(["S1"])], ExecutionContext())


def test_params_validation_short_must_be_less_than_long():
    with pytest.raises(Exception):
        SectorTrendFilterNode.Params(short=120, long=60)
