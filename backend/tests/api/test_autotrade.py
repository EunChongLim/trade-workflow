"""S4 자동매매 API — GET status / PUT·DELETE active-spec.

PUT 경계검증: Trade(mode=실테스트) 노드 ≥1개 (백테스트/실운영 스펙을
무인 활성화하는 footgun 차단, ADR 0005 개정 S4). get_settings/get_ledger를
tmp로 오버라이드해 실 .cache 오염 없이 격리.
"""

from __future__ import annotations

import pytest

from swing_trader.autotrade.ledger import PaperLedger
from swing_trader.dependencies import get_ledger, get_settings
from swing_trader.main import app
from swing_trader.settings import SettingsStore

_VALID_SPEC = {
    "nodes": [
        {"id": "src", "type": "custom_tickers_source",
         "params": {"tickers": ["005930"]}},
        {"id": "tr", "type": "trade", "params": {"mode": "실테스트"}},
    ],
    "edges": [{"source": "src", "target": "tr"}],
}
_BACKTEST_SPEC = {
    "nodes": [
        {"id": "src", "type": "custom_tickers_source",
         "params": {"tickers": ["005930"]}},
        {"id": "bt", "type": "trade",
         "params": {"mode": "백테스트", "start_date": "2025-01-05",
                    "end_date": "2025-01-05", "max_positions": 1,
                    "hold_days": 2}},
    ],
    "edges": [{"source": "src", "target": "bt"}],
}


@pytest.fixture
def at_client(client, tmp_path):
    settings = SettingsStore(tmp_path / "settings.json")
    ledger = PaperLedger(tmp_path / "swing-trader.db")
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_ledger] = lambda: ledger
    yield client, settings, ledger
    app.dependency_overrides.clear()


def test_put_active_spec_rejects_spec_without_paper_trade_node(at_client):
    c, _, _ = at_client
    r = c.put("/autotrade/active-spec", json=_BACKTEST_SPEC)
    assert r.status_code == 422, r.text


def test_put_active_spec_accepts_valid_paper_spec(at_client):
    c, _, _ = at_client
    r = c.put("/autotrade/active-spec", json=_VALID_SPEC)
    assert r.status_code == 200, r.text


def test_status_get_then_put_active_then_delete(at_client):
    c, _, _ = at_client
    s = c.get("/autotrade/status").json()
    assert s["active"] is False and s["has_active_spec"] is False

    assert c.put("/autotrade/active-spec", json=_VALID_SPEC).status_code == 200
    s = c.get("/autotrade/status").json()
    assert s["active"] is True and s["has_active_spec"] is True

    assert c.delete("/autotrade/active-spec").status_code == 200
    s = c.get("/autotrade/status").json()
    assert s["has_active_spec"] is False and s["active"] is False


def test_put_active_spec_clears_trading_stop(at_client):
    # Q1: 정지 상태에서 PUT(명시 재활성) → 트레이딩 중지 해제(전진 재개).
    c, settings, _ = at_client
    from swing_trader.autotrade.scheduler import AutotradeStore

    AutotradeStore(settings).set_stopped("KIS persistently down")
    assert c.get("/autotrade/status").json()["stopped"] is True

    assert c.put("/autotrade/active-spec", json=_VALID_SPEC).status_code == 200
    s = c.get("/autotrade/status").json()
    assert s["stopped"] is False and s["active"] is True
