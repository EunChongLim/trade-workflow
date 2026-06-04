"""SectorMomentumFilterNode 테스트 — 전체 시장 업종 상승률 순위 상위 N (④ 업종 쏠림).

전체 시장 업종(get_all_tickers→get_industry)의 업종지수 N일 수익률 순위 상위 top_n
업종에 속한 입력 종목만 통과. 절대 추세(⑤)와 달리 상대 순위.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import SectorMomentumFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, index_ohlcv=None, industry=None, all_tickers=None):
        self._index_ohlcv = index_ohlcv or {}
        self._industry = industry or {}
        self._all_tickers = all_tickers or []

    def get_ohlcv(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):
        return pd.DataFrame(
            {"ticker": list(self._all_tickers), "name": list(self._all_tickers)}
        )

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


def _idx_with_return(ret, period=20):
    """period일 수익률이 정확히 ret인 업종지수 시계열 + 기준일."""
    dates = pd.bdate_range("2025-06-02", periods=period + 1)
    closes = {d: 100.0 * (1 + ret * i / period) for i, d in enumerate(dates)}
    return _index_frame(closes), dates[-1].date()


def _input_df(tickers):
    return pd.DataFrame({"ticker": list(tickers)})


def test_metadata():
    assert SectorMomentumFilterNode.category == NodeCategory.FILTER
    assert SectorMomentumFilterNode.type_name == "sector_momentum_filter"


def test_top_n_industries_by_momentum_pass():
    rets = {"0013": 0.20, "0008": 0.15, "0011": 0.10, "0021": 0.05, "0017": -0.05}
    idx_map = {}
    ref = None
    for c, r in rets.items():
        idx_map[c], ref = _idx_with_return(r)
    universe = {"U13": "0013", "U08": "0008", "U11": "0011", "U21": "0021", "U17": "0017"}
    members = {"S1": "0013", "S2": "0008", "S3": "0011", "S4": "0021", "S5": "0017"}
    ds = _FakeDataSource(
        index_ohlcv=idx_map,
        industry={**universe, **members},
        all_tickers=list(universe),
    )
    ctx = ExecutionContext(data_source=ds, reference_time=ref)
    out = SectorMomentumFilterNode(
        SectorMomentumFilterNode.Params(period=20, top_n=3)
    ).run([_input_df(["S1", "S2", "S3", "S4", "S5"])], ctx)
    # 상위 3 업종(0013 +20% / 0008 +15% / 0011 +10%)에 속한 S1·S2·S3만 통과
    assert set(out["ticker"]) == {"S1", "S2", "S3"}
    assert list(out.columns) == ["ticker"]


def test_unknown_industry_excluded():
    frame, ref = _idx_with_return(0.2)
    ds = _FakeDataSource(
        index_ohlcv={"0013": frame}, industry={"U13": "0013"}, all_tickers=["U13"]
    )
    ctx = ExecutionContext(data_source=ds, reference_time=ref)
    out = SectorMomentumFilterNode(SectorMomentumFilterNode.Params(top_n=3)).run(
        [_input_df(["X1"])], ctx
    )
    assert len(out) == 0  # X1 업종 미상 → 탈락


def test_empty_input_returns_empty():
    ds = _FakeDataSource()
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 12, 1))
    out = SectorMomentumFilterNode(SectorMomentumFilterNode.Params()).run(
        [_input_df([])], ctx
    )
    assert len(out) == 0


def test_requires_data_source():
    node = SectorMomentumFilterNode(SectorMomentumFilterNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([_input_df(["S1"])], ExecutionContext())


def test_params_validation():
    with pytest.raises(Exception):
        SectorMomentumFilterNode.Params(top_n=0)
    with pytest.raises(Exception):
        SectorMomentumFilterNode.Params(period=0)
