"""MarketCapTopNFilterNode 테스트.

KOSPI200 노드의 대체 레시피 부품 — '전체 시장' Source + 이 '시가총액 상위 N'
Filter로 KOSPI200을 근사한다 (ADR 0004 2026-05-17 개정). 날짜 처리는
ExecutionContext.reference_time을 명시 주입하여 결정성 확보.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import MarketCapTopNFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, market_cap: pd.DataFrame | None = None):
        self._market_cap = market_cap
        self.market_cap_calls: list[tuple[list[str], date | None]] = []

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
    ) -> pd.DataFrame:
        self.market_cap_calls.append((list(tickers), reference_date))
        if self._market_cap is None:
            raise NotImplementedError
        return self._market_cap[self._market_cap["ticker"].isin(tickers)].copy()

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


def _caps(rows: list[tuple[str, int]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"ticker": t, "market_cap": c} for t, c in rows],
        columns=["ticker", "market_cap"],
    )


def test_keeps_only_top_n_by_market_cap_descending():
    df_in = pd.DataFrame(
        [{"ticker": t, "name": t} for t in ["A", "B", "C", "D", "E"]]
    )
    caps = _caps([("A", 100), ("B", 500), ("C", 300), ("D", 900), ("E", 200)])
    fake = _FakeDataSource(market_cap=caps)
    ctx = ExecutionContext(data_source=fake)

    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=3))
    out = node.run([df_in], ctx)

    # 시총 상위 3: D(900) > B(500) > C(300); A/E 탈락
    assert set(out["ticker"]) == {"D", "B", "C"}


def test_preserves_input_columns_and_does_not_increase_rows():
    df_in = pd.DataFrame(
        [
            {"ticker": "A", "name": "A", "score_volume": 1.0},
            {"ticker": "B", "name": "B", "score_volume": 2.0},
        ]
    )
    fake = _FakeDataSource(market_cap=_caps([("A", 100), ("B", 200)]))
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=1))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert list(out["ticker"]) == ["B"]
    assert set(out.columns) == {"ticker", "name", "score_volume"}
    assert len(out) <= len(df_in)


def test_tie_broken_by_ticker_ascending_at_boundary():
    # B, C 동점(300). top_n=2 → A(500) + 동점 중 ticker asc로 B 통과, C 탈락.
    df_in = pd.DataFrame([{"ticker": t, "name": t} for t in ["A", "B", "C"]])
    fake = _FakeDataSource(
        market_cap=_caps([("A", 500), ("B", 300), ("C", 300)])
    )
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=2))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert set(out["ticker"]) == {"A", "B"}


def test_ticker_without_market_cap_is_skipped():
    df_in = pd.DataFrame([{"ticker": t, "name": t} for t in ["A", "B", "C"]])
    # C는 시총 데이터 없음 → top_n이 커도 통과 불가
    fake = _FakeDataSource(market_cap=_caps([("A", 100), ("B", 200)]))
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=10))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert set(out["ticker"]) == {"A", "B"}


def test_top_n_larger_than_input_passes_all_with_cap():
    df_in = pd.DataFrame([{"ticker": t, "name": t} for t in ["A", "B"]])
    fake = _FakeDataSource(market_cap=_caps([("A", 100), ("B", 200)]))
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=200))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert set(out["ticker"]) == {"A", "B"}


def test_empty_input_returns_empty_preserving_columns():
    df_in = pd.DataFrame(columns=["ticker", "name"])
    fake = _FakeDataSource(market_cap=_caps([]))
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=5))
    out = node.run([df_in], ExecutionContext(data_source=fake))

    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_raises_when_context_has_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A", "name": "A"}])
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=1))
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_metadata():
    assert MarketCapTopNFilterNode.category == NodeCategory.FILTER
    assert MarketCapTopNFilterNode.type_name == "market_cap_top_n_filter"
    assert MarketCapTopNFilterNode.display_name  # 비어있지 않음


def test_top_n_must_be_at_least_one():
    with pytest.raises(Exception):
        MarketCapTopNFilterNode.Params(top_n=0)


def test_market_cap_queried_at_context_reference_time():
    # Backtest 모드 일관: get_market_cap 호출 시 reference_date=context.now()
    df_in = pd.DataFrame([{"ticker": "A", "name": "A"}])
    fake = _FakeDataSource(market_cap=_caps([("A", 100)]))
    ref = date(2026, 5, 14)
    node = MarketCapTopNFilterNode(MarketCapTopNFilterNode.Params(top_n=1))
    node.run([df_in], ExecutionContext(data_source=fake, reference_time=ref))

    assert fake.market_cap_calls == [(["A"], ref)]
