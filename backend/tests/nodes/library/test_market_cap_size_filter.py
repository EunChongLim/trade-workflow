"""MarketCapSizeFilterNode 테스트.

KOSPI200 노드 대체 — KIS .mst 내장 KRX 시총규모(대형/중형/소형) 분류로
필터한다. API 호출 0 (ADR 0004 2026-05-17 재개정: 시총상위N은 KIS
EGW00201 초당한도로 폐기, 벌크 30캡). '전체 시장' + 이 필터(대형/중형)
가 KOSPI200 근사.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import MarketCapSizeFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, cap_size: pd.DataFrame | None = None):
        self._cap_size = cap_size
        self.cap_size_calls: list[list[str]] = []

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        self.cap_size_calls.append(list(tickers))
        if self._cap_size is None:
            raise NotImplementedError
        return self._cap_size[self._cap_size["ticker"].isin(tickers)].copy()

    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(
        self, start: date, end: date
    ) -> list[date]:  # pragma: no cover
        raise NotImplementedError


def _sizes(rows: list[tuple[str, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"ticker": t, "cap_size": s} for t, s in rows],
        columns=["ticker", "cap_size"],
    )


def test_keeps_only_tickers_in_selected_size():
    df_in = pd.DataFrame(
        [{"ticker": t, "name": t} for t in ["A", "B", "C"]]
    )
    cs = _sizes([("A", "large"), ("B", "mid"), ("C", "small")])
    fake = _FakeDataSource(cap_size=cs)

    node = MarketCapSizeFilterNode(MarketCapSizeFilterNode.Params(sizes=["large"]))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert set(out["ticker"]) == {"A"}


def test_multiple_sizes_kept():
    df_in = pd.DataFrame([{"ticker": t, "name": t} for t in ["A", "B", "C"]])
    cs = _sizes([("A", "large"), ("B", "mid"), ("C", "small")])
    node = MarketCapSizeFilterNode(
        MarketCapSizeFilterNode.Params(sizes=["large", "mid"])
    )
    out = node.run([df_in], ExecutionContext(data_source=_FakeDataSource(cs)))
    assert set(out["ticker"]) == {"A", "B"}


def test_preserves_columns_and_does_not_increase_rows():
    df_in = pd.DataFrame(
        [
            {"ticker": "A", "name": "A", "score_volume": 1.0},
            {"ticker": "B", "name": "B", "score_volume": 2.0},
        ]
    )
    cs = _sizes([("A", "large"), ("B", "small")])
    node = MarketCapSizeFilterNode(MarketCapSizeFilterNode.Params(sizes=["large"]))
    out = node.run([df_in], ExecutionContext(data_source=_FakeDataSource(cs)))
    assert list(out["ticker"]) == ["A"]
    assert set(out.columns) == {"ticker", "name", "score_volume"}
    assert len(out) <= len(df_in)


def test_unclassified_or_unknown_ticker_dropped():
    df_in = pd.DataFrame([{"ticker": t, "name": t} for t in ["A", "B", "C"]])
    # B = 미분류(""), C = 마스터에 없음(cap_size 행 자체 없음)
    cs = _sizes([("A", "large"), ("B", "")])
    node = MarketCapSizeFilterNode(MarketCapSizeFilterNode.Params(sizes=["large"]))
    out = node.run([df_in], ExecutionContext(data_source=_FakeDataSource(cs)))
    assert set(out["ticker"]) == {"A"}


def test_empty_input_returns_empty_preserving_columns():
    df_in = pd.DataFrame(columns=["ticker", "name"])
    node = MarketCapSizeFilterNode(MarketCapSizeFilterNode.Params(sizes=["large"]))
    out = node.run([df_in], ExecutionContext(data_source=_FakeDataSource(_sizes([]))))
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_raises_when_context_has_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A", "name": "A"}])
    node = MarketCapSizeFilterNode(MarketCapSizeFilterNode.Params(sizes=["large"]))
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_metadata():
    assert MarketCapSizeFilterNode.category == NodeCategory.FILTER
    assert MarketCapSizeFilterNode.type_name == "market_cap_size_filter"
    assert MarketCapSizeFilterNode.display_name


def test_params_default_and_validation():
    # 기본값 = 대형+중형 (KOSPI200 근사)
    assert MarketCapSizeFilterNode.Params().sizes == ["large", "mid"]
    # 빈 리스트 거부
    with pytest.raises(Exception):
        MarketCapSizeFilterNode.Params(sizes=[])
    # 허용되지 않은 규모 값 거부 (large/mid/small만)
    with pytest.raises(Exception):
        MarketCapSizeFilterNode.Params(sizes=["huge"])
