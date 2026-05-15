from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory, ParamsBase
from swing_trader.nodes.library.sources import KOSPI200SourceNode


class _FakeDataSource(DataSource):
    """테스트용 in-memory 데이터 소스."""

    def __init__(self, kospi200: pd.DataFrame):
        self.kospi200_df = kospi200
        self.kospi200_calls: list[date | None] = []

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        self.kospi200_calls.append(reference_date)
        return self.kospi200_df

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


def test_kospi200_source_metadata():
    assert KOSPI200SourceNode.category == NodeCategory.SOURCE
    assert KOSPI200SourceNode.type_name == "kospi200_source"
    assert KOSPI200SourceNode.display_name  # 비어있지 않음


def test_kospi200_source_returns_ticker_and_name_from_data_source():
    df = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )
    fake = _FakeDataSource(kospi200=df)
    ctx = ExecutionContext(data_source=fake)

    out = KOSPI200SourceNode(ParamsBase()).run([], ctx)

    assert list(out["ticker"]) == ["005930", "000660"]
    assert list(out["name"]) == ["삼성전자", "SK하이닉스"]
    # reference_date는 MVP 0에서 None (Live 모드)
    assert fake.kospi200_calls == [None]


def test_kospi200_source_raises_when_context_has_no_data_source():
    with pytest.raises(RuntimeError, match="DataSource"):
        KOSPI200SourceNode(ParamsBase()).run([], ExecutionContext())
