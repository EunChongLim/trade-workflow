"""POST /pipeline/run 테스트 — 정상 케이스. 에러 매핑은 test_errors.py."""

from datetime import date

import pandas as pd
import pytest
from starlette.websockets import WebSocketDisconnect

from swing_trader.data_sources import DataSource
from swing_trader.dependencies import get_data_source
from swing_trader.main import app


class _FakeDataSource(DataSource):
    """3-노드 통합 시나리오: 005930은 박스권 돌파, 000660은 미돌파."""

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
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

    def get_market_cap_size(
        self, tickers: list[str]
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
            {"id": "src", "type": "all_market_source", "params": {}},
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


# ─────────────────────────────────────────────────────────────────────
# WebSocket /ws/pipeline/run — date 컬럼 직렬화 회귀
#
# Backtest 결과의 entry_date/exit_date는 Python date 객체. WS done 이벤트가
# 이를 JSON으로 직렬화하지 못하면 연결이 끊겨 프론트가 "실행 중"에 고착된다
# (유닛 테스트가 WS 직렬화 경로를 안 타서 놓쳤던 버그).
# ─────────────────────────────────────────────────────────────────────


class _BacktestWsDataSource(DataSource):
    """custom_tickers_source 이름 + backtest 시뮬레이션용 ohlcv/business_days."""

    def get_ohlcv(self, tickers, start, end):
        if "005930" not in tickers:
            return pd.DataFrame(
                columns=["ticker", "date", "open", "high", "low", "close", "volume"]
            )
        rows = [
            {
                "ticker": "005930",
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": 1000,
            }
            for d, o, h, lo, c in zip(
                [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                [100.0, 102.0, 104.0],
                [103.0, 105.0, 107.0],
                [99.0, 101.0, 103.0],
                [101.0, 103.0, 106.0],
            )
        ]
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):
        return pd.DataFrame(
            [{"ticker": t, "name": "삼성전자"} for t in tickers if t == "005930"],
            columns=["ticker", "name"],
        )

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
        return [d for d in days if start <= d <= end]


@pytest.fixture
def ws_backtest_data_source():
    fake = _BacktestWsDataSource()
    prev = getattr(app.state, "data_source", None)
    app.state.data_source = fake
    yield fake
    app.state.data_source = prev


def _drain_ws(ws) -> list[dict]:
    events: list[dict] = []
    try:
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev.get("type") in ("done", "cancelled", "fatal"):
                break
    except WebSocketDisconnect:
        pass
    return events


def test_ws_backtest_done_serializes_date_columns(client, ws_backtest_data_source):
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2025-01-05",
                    "end_date": "2025-01-05",
                    "max_positions": 1,
                    "hold_days": 2,
                },
            },
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2025-01-05",
    }

    with client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": spec})
        events = _drain_ws(ws)

    types = [e["type"] for e in events]
    # done 이벤트가 도착해야 함 (직렬화 실패로 연결이 끊기면 안 됨)
    assert "done" in types, f"no done event; got {types}"
    done = next(e for e in events if e["type"] == "done")
    rows = done["result"]["node_results"]["bt"]
    assert len(rows) == 1
    row = rows[0]
    assert row["ticker"] == "005930"
    # date 컬럼이 ISO 문자열로 직렬화되어야 함 (raw date면 JSON 직렬화 불가)
    assert row["entry_date"] == "2025-01-06"
    assert row["exit_date"] == "2025-01-08"
