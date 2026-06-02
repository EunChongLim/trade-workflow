from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.sources import (
    AllMarketSourceNode,
    CustomTickersSourceNode,
    PositionsSourceNode,
    WatchlistSourceNode,
)


class _FakeDataSource(DataSource):
    """테스트용 in-memory 데이터 소스."""

    def __init__(
        self,
        ticker_names: pd.DataFrame | None = None,
        all_tickers: pd.DataFrame | None = None,
    ):
        self.ticker_names_df = ticker_names
        self.all_tickers_df = all_tickers
        self.all_tickers_calls: list[tuple[bool, date | None]] = []
        self.ticker_names_calls: list[list[str]] = []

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

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        self.ticker_names_calls.append(list(tickers))
        if self.ticker_names_df is None:
            raise NotImplementedError
        return self.ticker_names_df[self.ticker_names_df["ticker"].isin(tickers)].copy()

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        self.all_tickers_calls.append((include_kosdaq, reference_date))
        if self.all_tickers_df is None:
            raise NotImplementedError
        return self.all_tickers_df

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError


# ----------------------------- CustomTickersSourceNode -----------------------------


def test_custom_tickers_source_metadata():
    assert CustomTickersSourceNode.category == NodeCategory.SOURCE
    assert CustomTickersSourceNode.type_name == "custom_tickers_source"


def test_custom_tickers_source_returns_ticker_with_name_from_data_source():
    # 사용자가 ticker만 입력 → DataSource.get_ticker_names로 name 채움
    names = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )
    fake = _FakeDataSource(ticker_names=names)
    ctx = ExecutionContext(data_source=fake)

    node = CustomTickersSourceNode(
        CustomTickersSourceNode.Params(tickers=["005930", "000660"])
    )
    out = node.run([], ctx)

    assert list(out["ticker"]) == ["005930", "000660"]
    assert list(out["name"]) == ["삼성전자", "SK하이닉스"]
    assert fake.ticker_names_calls == [["005930", "000660"]]


def test_custom_tickers_source_preserves_input_order_even_if_data_source_reorders():
    # DataSource 응답이 다른 순서여도 사용자 입력 순서 유지
    names = pd.DataFrame(
        [
            {"ticker": "000660", "name": "SK하이닉스"},
            {"ticker": "005930", "name": "삼성전자"},
        ]
    )
    fake = _FakeDataSource(ticker_names=names)
    node = CustomTickersSourceNode(
        CustomTickersSourceNode.Params(tickers=["005930", "000660"])
    )
    out = node.run([], ExecutionContext(data_source=fake))
    assert list(out["ticker"]) == ["005930", "000660"]


def test_custom_tickers_source_handles_unknown_ticker_with_empty_name():
    # DataSource가 모르는 ticker도 사용자가 입력했다면 결과에 포함하되 name은 빈 문자열
    names = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    fake = _FakeDataSource(ticker_names=names)
    node = CustomTickersSourceNode(
        CustomTickersSourceNode.Params(tickers=["005930", "999999"])
    )
    out = node.run([], ExecutionContext(data_source=fake))

    by_ticker = out.set_index("ticker")
    assert by_ticker.loc["005930", "name"] == "삼성전자"
    assert by_ticker.loc["999999", "name"] == ""


def test_custom_tickers_source_raises_when_no_data_source():
    node = CustomTickersSourceNode(
        CustomTickersSourceNode.Params(tickers=["005930"])
    )
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([], ExecutionContext())


def test_custom_tickers_source_params_validation():
    # 빈 ticker 리스트 거부
    with pytest.raises(Exception):
        CustomTickersSourceNode.Params(tickers=[])


# ----------------------------- AllMarketSourceNode -----------------------------


def test_all_market_source_metadata():
    assert AllMarketSourceNode.category == NodeCategory.SOURCE
    assert AllMarketSourceNode.type_name == "all_market_source"


def test_all_market_source_returns_data_source_listing():
    listing = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
            {"ticker": "035420", "name": "NAVER"},
        ]
    )
    fake = _FakeDataSource(all_tickers=listing)
    node = AllMarketSourceNode(AllMarketSourceNode.Params(include_kosdaq=False))
    out = node.run([], ExecutionContext(data_source=fake))

    assert list(out["ticker"]) == ["005930", "000660", "035420"]
    assert fake.all_tickers_calls == [(False, None)]


def test_all_market_source_passes_include_kosdaq_flag():
    fake = _FakeDataSource(all_tickers=pd.DataFrame(columns=["ticker", "name"]))
    node = AllMarketSourceNode(AllMarketSourceNode.Params(include_kosdaq=True))
    node.run([], ExecutionContext(data_source=fake))
    assert fake.all_tickers_calls == [(True, None)]


def test_all_market_source_raises_when_no_data_source():
    node = AllMarketSourceNode(AllMarketSourceNode.Params(include_kosdaq=False))
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([], ExecutionContext())


# ----------------------------- WatchlistSourceNode -----------------------------


def test_watchlist_source_metadata():
    assert WatchlistSourceNode.category == NodeCategory.SOURCE
    assert WatchlistSourceNode.type_name == "watchlist_source"


def test_watchlist_source_emits_injected_watchlist():
    # 엔진(Trade 메타노드)이 주입한 현재 watchlist를 그대로 방출 (ADR 0008 슬라이스 1)
    ctx = ExecutionContext(
        watchlist=(
            {"ticker": "005930", "name": "삼성전자", "register_date": "2024-01-02"},
            {"ticker": "000660", "name": "SK하이닉스", "register_date": "2024-01-05"},
        )
    )
    node = WatchlistSourceNode(WatchlistSourceNode.Params())
    out = node.run([], ctx)

    assert list(out["ticker"]) == ["005930", "000660"]
    assert list(out["register_date"]) == ["2024-01-02", "2024-01-05"]


def test_watchlist_source_empty_when_not_injected():
    # 주입 없으면 빈 DataFrame이되 Source 계약(ticker 컬럼)은 유지
    node = WatchlistSourceNode(WatchlistSourceNode.Params())
    out = node.run([], ExecutionContext())

    assert len(out) == 0
    assert "ticker" in out.columns


# ----------------------------- PositionsSourceNode -----------------------------


def test_positions_source_metadata():
    assert PositionsSourceNode.category == NodeCategory.SOURCE
    assert PositionsSourceNode.type_name == "positions_source"


def test_positions_source_emits_injected_positions():
    # 엔진이 주입한 현재 보유 포지션(청산 역할 입력)을 방출
    ctx = ExecutionContext(
        positions=(
            {"ticker": "005930", "name": "삼성전자", "qty": 10, "avg_price": 70000.0},
        )
    )
    node = PositionsSourceNode(PositionsSourceNode.Params())
    out = node.run([], ctx)

    assert list(out["ticker"]) == ["005930"]
    assert list(out["qty"]) == [10]


def test_positions_source_empty_when_not_injected():
    node = PositionsSourceNode(PositionsSourceNode.Params())
    out = node.run([], ExecutionContext())

    assert len(out) == 0
    assert "ticker" in out.columns
