"""노드 우회(bypass)의 HTTP 경계 — 422 거부 · 무호출 · 런 스냅샷 기록.

.scratch/product-benchmark/issues/07 B·C항. 실험용(우회 포함) 스펙이 무인
데몬에 실리는 사고를 막는 것이 C항의 목적 — 모의 하드가드(ADR 0006) 정신.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.autotrade.ledger import PaperLedger
from swing_trader.data_sources import DataSource
from swing_trader.dependencies import get_data_source, get_ledger, get_settings
from swing_trader.main import app
from swing_trader.settings import SettingsStore


class _LandmineDataSource(DataSource):
    """모든 데이터 호출이 폭발하는 소스 — 우회 노드의 무호출 계약 증명용.

    우회가 새면 (KIS를 부르면) 여기서 즉시 터진다. 실행 경로가 정말로 소스를
    안 건드렸다는 것을 200 응답 자체가 증명한다.
    """

    def _boom(self, what: str):  # pragma: no cover - 통과 시 호출되지 않음
        raise AssertionError(f"우회 노드가 데이터 소스를 호출했다: {what}")

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
            ]
        )

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self._boom("get_ohlcv")

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        self._boom("get_investor_net_buy")

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        self._boom("get_market_cap")

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        self._boom("get_ticker_names")

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        self._boom("get_market_cap_size")

    def get_business_days(self, start: date, end: date) -> list[date]:
        self._boom("get_business_days")


@pytest.fixture
def landmine_source():
    app.dependency_overrides[get_data_source] = lambda: _LandmineDataSource()
    yield
    app.dependency_overrides.clear()


def _spec(*, disabled_filter: bool) -> dict:
    return {
        "nodes": [
            {"id": "src", "type": "all_market_source", "params": {}},
            {
                "id": "flt",
                "type": "box_breakout_filter",
                "params": {"box_period": 3, "breakout_pct": 5.0},
                "disabled": disabled_filter,
            },
            {"id": "out", "type": "result_list", "params": {}},
        ],
        "edges": [
            {"source": "src", "target": "flt"},
            {"source": "flt", "target": "out"},
        ],
        "reference_time": "2026-05-14",
    }


def test_bypassed_filter_runs_without_touching_the_data_source(
    client, landmine_source
):
    r = client.post("/pipeline/run", json=_spec(disabled_filter=True))
    assert r.status_code == 200, r.text
    data = r.json()
    # 상류 2종목이 필터를 그대로 통과
    assert [row["ticker"] for row in data["node_results"]["out"]] == [
        "005930",
        "000660",
    ]


def test_enabled_filter_does_touch_the_data_source(client, landmine_source):
    # 위 테스트의 위양성 방지 — 켜져 있으면 OHLCV를 부르고 지뢰가 터진다.
    r = client.post("/pipeline/run", json=_spec(disabled_filter=False))
    assert r.status_code == 500, r.text


def test_bypassing_a_source_node_is_rejected_with_422(client):
    payload = {
        "nodes": [
            {"id": "src", "type": "all_market_source", "params": {}, "disabled": True},
        ],
        "edges": [],
    }
    r = client.post("/pipeline/run", json=payload)
    assert r.status_code == 422, r.text
    assert "src" in r.json()["detail"]


def test_run_snapshot_records_disabled_flag(client, stores, landmine_source):
    client.post(
        "/pipeline/run?workspace=user/bypass-test",
        json=_spec(disabled_filter=True),
    )
    rec = stores.run_history.latest_for("user/bypass-test")
    assert rec is not None
    by_id = {n["id"]: n for n in rec.spec_nodes}
    # 이슈 08의 스펙 diff가 「활성 → 우회」로 읽을 수 있는 근거
    assert by_id["flt"]["disabled"] is True
    assert by_id["src"]["disabled"] is False


# ── C. 자동매매 가드 ─────────────────────────────────────────────────

_PAPER_SPEC = {
    "nodes": [
        {
            "id": "src",
            "type": "custom_tickers_source",
            "params": {"tickers": ["005930"]},
        },
        {"id": "tr", "type": "trade",
         "params": {"mode": "실테스트", "max_positions": 1,
                    "stop_loss_pct": 0.05}},
    ],
    "edges": [{"source": "src", "target": "tr"}],
}


@pytest.fixture
def at_client(client, tmp_path):
    settings = SettingsStore(tmp_path / "settings.json")
    ledger = PaperLedger(tmp_path / "swing-trader.db")
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_ledger] = lambda: ledger
    yield client
    app.dependency_overrides.clear()


def test_active_spec_rejects_bypassed_node_and_names_it(at_client):
    spec = {
        "nodes": [
            _PAPER_SPEC["nodes"][0],
            {
                "id": "flt",
                "type": "box_breakout_filter",
                "params": {"box_period": 3, "breakout_pct": 5.0},
                "disabled": True,
            },
            _PAPER_SPEC["nodes"][1],
        ],
        "edges": [
            {"source": "src", "target": "flt"},
            {"source": "flt", "target": "tr"},
        ],
    }
    r = at_client.put("/autotrade/active-spec", json=spec)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "flt" in detail  # 어느 노드가 우회 상태인지 명시
    # 거부됐으니 활성화도 안 됐다
    assert at_client.get("/autotrade/status").json()["has_active_spec"] is False


def test_active_spec_still_accepts_spec_without_bypass(at_client):
    r = at_client.put("/autotrade/active-spec", json=_PAPER_SPEC)
    assert r.status_code == 200, r.text
    assert at_client.get("/autotrade/status").json()["has_active_spec"] is True
