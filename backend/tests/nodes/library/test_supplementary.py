"""Phase 1 완성 작업 단위 2 — 보조 Filter/Score 노드 단위 테스트.

대상 노드:
- TotalScoreNode (Score)
- TradingValueThresholdFilterNode (Filter)
- RSIRangeFilterNode (Filter)
- GoldenCrossFilterNode (Filter)
- BollingerBreakoutFilterNode (Filter)
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.filters import (
    BollingerBreakoutFilterNode,
    BollingerBreakoutFilterParams,
    GoldenCrossFilterNode,
    GoldenCrossFilterParams,
    RSIRangeFilterNode,
    RSIRangeFilterParams,
    TradingValueThresholdFilterNode,
    TradingValueThresholdParams,
)
from swing_trader.nodes.library.scores import TotalScoreNode, TotalScoreParams


class _FakeOhlcvDataSource(DataSource):
    def __init__(self, ohlcv: pd.DataFrame):
        self._ohlcv = ohlcv

    def get_kospi200(self, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ohlcv(self, tickers, start, end) -> pd.DataFrame:
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):  # pragma: no cover
        raise NotImplementedError


def _ohlcv_rows(ticker: str, dates: list[str], closes: list[float], volumes: list[int] | None = None) -> list[dict]:
    vols = volumes if volumes is not None else [10_000] * len(dates)
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "open": c,
            "high": c + 1,
            "low": c - 1,
            "close": c,
            "volume": v,
        }
        for d, c, v in zip(dates, closes, vols)
    ]


# ─────────────────────────────────────────────────────────────────────
# TotalScoreNode
# ─────────────────────────────────────────────────────────────────────


def test_total_score_metadata():
    assert TotalScoreNode.type_name == "total_score"
    assert TotalScoreNode.category == NodeCategory.SCORE


def test_total_score_weighted_sum():
    node = TotalScoreNode(
        TotalScoreParams(weights={"score_volume": 0.5, "score_momentum": 0.3})
    )
    df = pd.DataFrame(
        [
            {"ticker": "A", "score_volume": 80.0, "score_momentum": 60.0},
            {"ticker": "B", "score_volume": 40.0, "score_momentum": 100.0},
        ]
    )
    out = node.run([df], ExecutionContext())
    # A: 80*0.5 + 60*0.3 = 40 + 18 = 58
    # B: 40*0.5 + 100*0.3 = 20 + 30 = 50
    assert out[out["ticker"] == "A"]["score_total"].iloc[0] == pytest.approx(58.0)
    assert out[out["ticker"] == "B"]["score_total"].iloc[0] == pytest.approx(50.0)


def test_total_score_missing_column_raises():
    node = TotalScoreNode(TotalScoreParams(weights={"score_volume": 1.0}))
    df = pd.DataFrame([{"ticker": "A", "score_momentum": 50.0}])
    with pytest.raises(NodeContractError, match="score_volume"):
        node.run([df], ExecutionContext())


def test_total_score_nan_propagates():
    node = TotalScoreNode(
        TotalScoreParams(weights={"score_volume": 0.5, "score_momentum": 0.5})
    )
    df = pd.DataFrame(
        [{"ticker": "A", "score_volume": 80.0, "score_momentum": float("nan")}]
    )
    out = node.run([df], ExecutionContext())
    assert pd.isna(out["score_total"].iloc[0])


def test_total_score_empty_weights_rejected():
    with pytest.raises(Exception, match="non-empty"):
        TotalScoreParams(weights={})


# ─────────────────────────────────────────────────────────────────────
# TradingValueThresholdFilterNode
# ─────────────────────────────────────────────────────────────────────


def test_trading_value_passes_above_threshold():
    dates = ["2024-12-20", "2024-12-23", "2024-12-24", "2024-12-26", "2024-12-27"]
    # A: close=10000, volume=10000 → 1억/일. 평균 1억. < 100억
    # B: close=10000, volume=2_000_000 → 200억/일. 평균 200억. > 100억
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", dates, [10_000] * 5, [10_000] * 5)
        + _ohlcv_rows("B", dates, [10_000] * 5, [2_000_000] * 5)
    )
    ds = _FakeOhlcvDataSource(ohlcv)
    node = TradingValueThresholdFilterNode(
        TradingValueThresholdParams(avg_period=5, min_value=10_000_000_000)
    )
    df = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 27))
    )
    assert list(out["ticker"]) == ["B"]


def test_trading_value_insufficient_data_dropped():
    # avg_period=5인데 데이터 3개 → 탈락
    ohlcv = pd.DataFrame(_ohlcv_rows("A", ["2024-12-23", "2024-12-24", "2024-12-26"], [10_000] * 3, [10**9] * 3))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = TradingValueThresholdFilterNode(
        TradingValueThresholdParams(avg_period=5, min_value=1.0)
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 27))
    )
    assert len(out) == 0


# ─────────────────────────────────────────────────────────────────────
# RSIRangeFilterNode
# ─────────────────────────────────────────────────────────────────────


def test_rsi_range_passes_in_range():
    # 단순화: 14일치 close에 균등 상승 → RSI 100 (모든 변화 양수)
    # 균형 데이터로 RSI 50 부근 만들기.
    dates = [f"2024-12-{d:02d}" for d in range(1, 17)]
    # 상승/하락 교차 — 균형 잡힌 RSI
    closes = [100, 102, 101, 103, 102, 104, 103, 105, 104, 106, 105, 107, 106, 108, 107, 109]
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = RSIRangeFilterNode(RSIRangeFilterParams(period=14, min=40, max=80))
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 16))
    )
    # RSI는 양수 변화가 더 많아서 50보다 큼 — 40~80 범위 안에 들어와야
    assert list(out["ticker"]) == ["A"]


def test_rsi_range_filters_outside_range():
    # 단조 상승만 → RSI=100 (loss=0). max=70이면 탈락
    dates = [f"2024-12-{d:02d}" for d in range(1, 17)]
    closes = [100 + i for i in range(16)]
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = RSIRangeFilterNode(RSIRangeFilterParams(period=14, min=30, max=70))
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 16))
    )
    assert len(out) == 0


def test_rsi_invalid_range_rejected():
    with pytest.raises(Exception, match="min"):
        RSIRangeFilterParams(period=14, min=80, max=20)


# ─────────────────────────────────────────────────────────────────────
# GoldenCrossFilterNode
# ─────────────────────────────────────────────────────────────────────


def test_golden_cross_passes_recent_crossover():
    # short=5, long=20, within_days=5 → 직전 5영업일 내 short이 long 상향 돌파
    # 20일 동안 낮은 가격 후 마지막 5일 급등 → short MA가 long MA를 넘음
    dates = [f"2024-12-{d:02d}" for d in range(1, 27)]
    closes = [100] * 20 + [200] * 6  # 20일 평탄 후 6일 급등
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = GoldenCrossFilterNode(
        GoldenCrossFilterParams(short=5, long=20, within_days=5)
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 26))
    )
    assert list(out["ticker"]) == ["A"]


def test_golden_cross_no_crossover_filtered():
    # 모든 종가 같음 → short = long = 같은 값. crossover 없음.
    dates = [f"2024-12-{d:02d}" for d in range(1, 27)]
    closes = [100.0] * 26
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = GoldenCrossFilterNode(
        GoldenCrossFilterParams(short=5, long=20, within_days=5)
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 26))
    )
    assert len(out) == 0


def test_golden_cross_short_long_validator():
    with pytest.raises(Exception, match="short"):
        GoldenCrossFilterParams(short=20, long=5)


# ─────────────────────────────────────────────────────────────────────
# BollingerBreakoutFilterNode
# ─────────────────────────────────────────────────────────────────────


def test_bollinger_upper_breakout_passes():
    # 20일 안정 후 마지막 close가 상단 돌파
    dates = [f"2024-12-{d:02d}" for d in range(1, 21)]
    closes = [100.0] * 19 + [150.0]  # 마지막 폭등
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = BollingerBreakoutFilterNode(
        BollingerBreakoutFilterParams(period=20, std_dev=2.0, direction="upper")
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 20))
    )
    assert list(out["ticker"]) == ["A"]


def test_bollinger_lower_breakout_passes():
    dates = [f"2024-12-{d:02d}" for d in range(1, 21)]
    closes = [100.0] * 19 + [50.0]  # 마지막 폭락
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = BollingerBreakoutFilterNode(
        BollingerBreakoutFilterParams(period=20, std_dev=2.0, direction="lower")
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 20))
    )
    assert list(out["ticker"]) == ["A"]


def test_bollinger_within_band_filtered():
    dates = [f"2024-12-{d:02d}" for d in range(1, 21)]
    closes = [100.0 + (i % 3) for i in range(20)]  # 작은 변동, 밴드 안
    ohlcv = pd.DataFrame(_ohlcv_rows("A", dates, closes))
    ds = _FakeOhlcvDataSource(ohlcv)
    node = BollingerBreakoutFilterNode(
        BollingerBreakoutFilterParams(period=20, std_dev=2.0, direction="upper")
    )
    df = pd.DataFrame([{"ticker": "A"}])
    out = node.run(
        [df], ExecutionContext(data_source=ds, reference_time=date(2024, 12, 20))
    )
    assert len(out) == 0


# ─────────────────────────────────────────────────────────────────────
# 라이브러리 등록
# ─────────────────────────────────────────────────────────────────────


def test_all_supplementary_nodes_registered():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    types = {cls.type_name for cls in ALL_LIBRARY_NODES}
    assert types >= {
        "total_score",
        "trading_value_threshold_filter",
        "rsi_range_filter",
        "golden_cross_filter",
        "bollinger_breakout_filter",
    }
