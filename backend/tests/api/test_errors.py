"""HTTP 경계에서의 에러 매핑.

PipelineValidationError → 400
NodeContractError → 500
NodeExecutionError → 500 (cause가 DataSourceError이면 502)
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource, DataSourceError
from swing_trader.dependencies import get_data_source
from swing_trader.main import app
from swing_trader.nodes.base import ExecutionContext, FilterNode, ParamsBase
from swing_trader.nodes.registry import register_node


class _NoOpDataSource(DataSource):
    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        return pd.DataFrame()

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError


class _FailingDataSource(DataSource):
    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        raise DataSourceError(source="kis", query="get_all_tickers")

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

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError


def _override(fake: DataSource):
    app.dependency_overrides[get_data_source] = lambda: fake


@pytest.fixture(autouse=True)
def _restore_overrides():
    yield
    app.dependency_overrides.clear()


def test_validation_error_returns_400(client):
    # 알 수 없는 노드 type → PipelineValidationError
    payload = {
        "nodes": [{"id": "n1", "type": "nonexistent_node"}],
        "edges": [],
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 400
    assert "Unknown node type" in response.json()["detail"]


def test_data_source_error_returns_502(client):
    _override(_FailingDataSource())
    payload = {
        "nodes": [{"id": "src", "type": "all_market_source"}],
        "edges": [],
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 502
    assert "kis" in response.json()["detail"]


def test_node_execution_error_returns_500(client):
    # data_source=None 주입 → AllMarketSourceNode가 RuntimeError raise
    app.dependency_overrides[get_data_source] = lambda: None
    payload = {
        "nodes": [{"id": "src", "type": "all_market_source"}],
        "edges": [],
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 500
    body = response.json()
    assert "DataSource" in body["detail"]
    assert body.get("node_id") == "src"


def test_node_contract_error_returns_500(client):
    # 테스트용 BadFilter를 추가 등록한 뒤 invariant를 위반시키면 500
    class BadFilter(FilterNode):
        type_name = "bad_filter_for_api"
        display_name = "Bad Filter"
        Params = ParamsBase

        def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
            # Filter invariant 위반: 행 늘림
            return pd.concat([df, df], ignore_index=True)

    register_node(BadFilter)
    _override(_NoOpDataSource())
    payload = {
        "nodes": [
            {"id": "src", "type": "all_market_source"},
            {"id": "bf", "type": "bad_filter_for_api"},
        ],
        "edges": [{"source": "src", "target": "bf"}],
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 500
    body = response.json()
    assert "contract violated" in body["detail"]
    assert body.get("node_id") == "bf"
