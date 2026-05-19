"""S4 자동매매 API — GET status / PUT·DELETE active-spec.

PUT 경계검증: Trade(mode=실테스트) 노드 ≥1개 (백테스트/실운영 스펙을
무인 활성화하는 footgun 차단, ADR 0005 개정 S4). get_settings/get_ledger를
tmp로 오버라이드해 실 .cache 오염 없이 격리.
"""

from __future__ import annotations

from datetime import date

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


def test_get_active_spec_null_then_content(at_client):
    # S5 "활성 스펙" 표시 출처 — 미설정 null, PUT 후 저장된 스펙 내용.
    c, _, _ = at_client
    assert c.get("/autotrade/active-spec").json() is None
    assert c.put("/autotrade/active-spec", json=_VALID_SPEC).status_code == 200
    spec = c.get("/autotrade/active-spec").json()
    assert spec is not None
    assert any(
        n["type"] == "trade" and n["params"].get("mode") == "실테스트"
        for n in spec["nodes"]
    )


def test_get_recent_orders_reflects_ledger(at_client):
    # S5 "최근 주문 시도" 패널 — S3 원장 의도(거부 포함) 노출.
    c, _, ledger = at_client
    assert c.get("/autotrade/recent-orders").json() == {"items": []}
    ledger.record_order(date(2026, 5, 20), "005930", "buy", 1, "X", "submitted")
    body = c.get("/autotrade/recent-orders").json()
    assert len(body["items"]) == 1
    assert body["items"][0]["ticker"] == "005930"
    assert body["items"][0]["submit_status"] == "submitted"


class _FakeFillsTC:
    def recent_fills(self, limit):
        return [{
            "order_no": "1", "ticker": "005930", "side": "buy",
            "filled_qty": 2, "avg_price": 70000.0, "time": "090000",
        }]

    def inquire_balance(self):
        return [{"ticker": "005930", "qty": 2, "avg_price": 70000.0}]


def test_get_recent_fills_envelope_none_then_fake(at_client):
    # Q1/Q4: trade_client None(KIS 미연결)→봉투 / 연결→실제 체결.
    from swing_trader.dependencies import get_trade_client
    c, _, _ = at_client

    app.dependency_overrides[get_trade_client] = lambda: None
    assert c.get("/autotrade/recent-fills").json() == {
        "kis_connected": False, "items": []
    }

    app.dependency_overrides[get_trade_client] = lambda: _FakeFillsTC()
    body = c.get("/autotrade/recent-fills").json()
    assert body["kis_connected"] is True
    assert body["items"][0]["ticker"] == "005930"
    assert body["items"][0]["side"] == "buy"


def test_get_paper_balance_envelope_none_then_fake(at_client):
    # S5 "모의 잔고" 패널 — 포지션 진실(KIS inquire_balance). 미연결→봉투.
    from swing_trader.dependencies import get_trade_client
    c, _, _ = at_client

    app.dependency_overrides[get_trade_client] = lambda: None
    assert c.get("/autotrade/paper-balance").json() == {
        "kis_connected": False, "items": []
    }

    app.dependency_overrides[get_trade_client] = lambda: _FakeFillsTC()
    body = c.get("/autotrade/paper-balance").json()
    assert body["kis_connected"] is True
    assert body["items"][0]["ticker"] == "005930"
    assert body["items"][0]["qty"] == 2


def test_put_active_spec_clears_trading_stop(at_client):
    # Q1: 정지 상태에서 PUT(명시 재활성) → 트레이딩 중지 해제(전진 재개).
    c, settings, _ = at_client
    from swing_trader.autotrade.scheduler import AutotradeStore

    AutotradeStore(settings).set_stopped("KIS persistently down")
    assert c.get("/autotrade/status").json()["stopped"] is True

    assert c.put("/autotrade/active-spec", json=_VALID_SPEC).status_code == 200
    s = c.get("/autotrade/status").json()
    assert s["stopped"] is False and s["active"] is True
