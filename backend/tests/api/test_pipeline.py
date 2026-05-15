"""POST /pipeline/run 테스트 — 정상 케이스. 에러 매핑은 test_errors.py."""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.dependencies import get_data_source
from swing_trader.main import app


class _FakeDataSource(DataSource):
    """3-노드 통합 시나리오: 005930은 박스권 돌파, 000660은 미돌파."""

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
            ]
        )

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

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        dates = ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]
        rows = []
        if "005930" in tickers:
            rows.extend(
                {
                    "ticker": "005930",
                    "date": pd.Timestamp(d),
                    "open": c,
                    "high": c + 2,
                    "low": c - 2,
                    "close": c,
                    "volume": 0,
                }
                for d, c in zip(dates, [90, 95, 100, 98, 110])
            )
        if "000660" in tickers:
            rows.extend(
                {
                    "ticker": "000660",
                    "date": pd.Timestamp(d),
                    "open": c,
                    "high": c + 2,
                    "low": c - 2,
                    "close": c,
                    "volume": 0,
                }
                for d, c in zip(dates, [200, 210, 215, 208, 211])
            )
        return pd.DataFrame(rows)


@pytest.fixture
def fake_data_source():
    fake = _FakeDataSource()
    app.dependency_overrides[get_data_source] = lambda: fake
    yield fake
    app.dependency_overrides.clear()


def test_post_pipeline_run_with_empty_spec_returns_empty_result(client):
    response = client.post("/pipeline/run", json={"nodes": [], "edges": []})
    assert response.status_code == 200
    data = response.json()
    assert data["node_results"] == {}
    assert data["terminal_node_ids"] == []


def test_post_pipeline_run_executes_three_node_scenario(client, fake_data_source):
    payload = {
        "nodes": [
            {"id": "src", "type": "kospi200_source", "params": {}},
            {
                "id": "flt",
                "type": "box_breakout_filter",
                "params": {"box_period": 3, "breakout_pct": 5.0},
            },
            {"id": "out", "type": "result_list", "params": {}},
        ],
        "edges": [
            {"source": "src", "target": "flt"},
            {"source": "flt", "target": "out"},
        ],
        "reference_time": "2026-05-14",
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["terminal_node_ids"] == ["out"]

    out_rows = data["node_results"]["out"]
    tickers = [row["ticker"] for row in out_rows]
    assert tickers == ["005930"]
