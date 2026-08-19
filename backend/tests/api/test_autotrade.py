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
        {"id": "tr", "type": "trade",
         "params": {"mode": "실테스트", "max_positions": 1,
                    "stop_loss_pct": 0.05}},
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


# ── 활성화 경계: "검증한 것과 다른 것이 도는" 스펙 거부 (감사 P0 #2 · P1 #9) ──


def _paper_spec(trade_params: dict, *, nodes=(), edges=()) -> dict:
    return {
        "nodes": [
            {"id": "src", "type": "custom_tickers_source",
             "params": {"tickers": ["005930"]}},
            *nodes,
            {"id": "tr", "type": "trade", "params": trade_params},
        ],
        "edges": [{"source": "src", "target": "tr"}, *edges],
    }


def test_put_rejects_paper_spec_without_any_exit_rule(at_client):
    # 청산 규칙 0 = 매도 경로가 한 번도 안 도는 봇. 15:40 스케줄러 스레드에는
    # 알림도 로그도 없으므로 **활성화 시점에** 거부해야 사용자가 안다.
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec",
        json=_paper_spec({"mode": "실테스트", "max_positions": 1}),
    )
    assert r.status_code == 422, r.text
    assert "청산 규칙" in r.text


def test_put_rejects_paper_spec_with_hold_days_only(at_client):
    # hold_days는 실테스트 미사용 — 백테스트 검증만 통과하는 형태를 막는다.
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec",
        json=_paper_spec(
            {"mode": "실테스트", "max_positions": 1, "hold_days": 3}
        ),
    )
    assert r.status_code == 422, r.text


def test_put_accepts_paper_spec_with_account_breaker_as_only_exit(at_client):
    # 계좌 차단기도 실제 매도를 내는 경로 — 셋 중 하나면 통과.
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec",
        json=_paper_spec(
            {"mode": "실테스트", "max_positions": 1, "account_stop_pct": 0.10}
        ),
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("role", ["타점", "퇴출", "청산"])
def test_put_rejects_paper_spec_with_unrun_role_wiring(at_client, role):
    # 실테스트는 발굴만 실행한다 — 배선된 역할은 조용히 무시된다. 활성화
    # 버튼이 그 사실을 숨기지 않도록 422로 끊는다.
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec",
        json=_paper_spec(
            {"mode": "실테스트", "max_positions": 1, "stop_loss_pct": 0.05},
            nodes=[{"id": "wl", "type": "watchlist_source", "params": {}}],
            edges=[{"source": "wl", "target": "tr", "target_port": role}],
        ),
    )
    assert r.status_code == 422, r.text
    assert "발굴 역할만" in r.text


def test_put_rejects_paper_spec_with_role_only_node_flattened_to_discovery(
    at_client,
):
    # 프론트가 target_port를 싣지 않아 역할 배선이 발굴로 납작해진 형태도 거부.
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec",
        json={
            "nodes": [
                {"id": "pos", "type": "positions_source", "params": {}},
                {"id": "liq", "type": "liquidation_signal",
                 "params": {"stop_loss_pct": 0.05}},
                {"id": "tr", "type": "trade",
                 "params": {"mode": "실테스트", "max_positions": 1,
                            "stop_loss_pct": 0.05}},
            ],
            "edges": [
                {"source": "pos", "target": "liq"},
                {"source": "liq", "target": "tr"},
            ],
        },
    )
    assert r.status_code == 422, r.text
    assert "liquidation_signal" in r.text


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


# ── 발굴/발주 분리: 활성화·비활성화가 미집행 의도를 남기지 않는다 ──


def test_put_active_spec_expires_pending_intents_from_previous_spec(at_client):
    """새 전략을 활성화했는데 다음 개장에 **옛 전략의 주문**이 나가면 안 된다.

    활성화 게이트가 네 겹으로 막아 온 "검증한 것과 다른 것이 돈다"가 발굴/
    발주 분리 이후 정확히 이 형태로 되살아난다 — 판정과 집행 사이에 스펙을
    갈아끼울 수 있게 됐기 때문이다.
    """
    c, _, ledger = at_client
    ledger.record_pending_intent(date(2026, 5, 19), "005930", "buy", 2)
    assert len(ledger.open_intents()) == 1

    assert c.put("/autotrade/active-spec", json=_VALID_SPEC).status_code == 200

    assert ledger.open_intents() == []
    assert ledger.orders_for_day(date(2026, 5, 19))[0]["submit_status"] == (
        "expired"
    )


def test_delete_active_spec_expires_pending_intents(at_client):
    # 비활성화했는데 다음 개장에 주문이 나가는 것은 킬 스위치가 아니다.
    c, _, ledger = at_client
    c.put("/autotrade/active-spec", json=_VALID_SPEC)
    ledger.record_pending_intent(date(2026, 5, 19), "005930", "buy", 2)

    assert c.delete("/autotrade/active-spec").status_code == 200
    assert ledger.open_intents() == []


# ── 활성 스펙의 이름 (캔버스 키) — "지금 무슨 전략이 도는가" ────────────────


def test_activation_can_carry_the_canvas_key_as_a_name(at_client):
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec?canvas_key=user/jeonhwang-v1", json=_VALID_SPEC
    )
    assert r.status_code == 200, r.text
    assert r.json()["active_spec_key"] == "user/jeonhwang-v1"
    assert r.json()["active_spec_activated_at"] is not None


def test_activation_without_a_canvas_key_stays_nameless(at_client):
    """저장하지 않은 초안 캔버스에는 이름이 없다 — 지어내지 않는다."""
    c, _, _ = at_client
    r = c.put("/autotrade/active-spec", json=_VALID_SPEC)
    assert r.json()["active_spec_key"] is None
    assert r.json()["has_active_spec"] is True


def test_the_name_does_not_leak_into_the_spec_that_runs(at_client):
    """실행되는 것은 스펙 본문이다 — 이름이 본문에 섞이면 안 된다."""
    c, _, _ = at_client
    c.put("/autotrade/active-spec?canvas_key=user/jeonhwang-v1", json=_VALID_SPEC)
    spec = c.get("/autotrade/active-spec").json()
    assert "canvas_key" not in spec
    assert [n["id"] for n in spec["nodes"]] == ["src", "tr"]


def test_replacing_the_spec_without_a_key_drops_the_old_name(at_client):
    c, _, _ = at_client
    c.put("/autotrade/active-spec?canvas_key=user/old", json=_VALID_SPEC)
    r = c.put("/autotrade/active-spec", json=_VALID_SPEC)
    assert r.json()["active_spec_key"] is None


def test_deactivation_drops_the_name_too(at_client):
    c, _, _ = at_client
    c.put("/autotrade/active-spec?canvas_key=user/jeonhwang-v1", json=_VALID_SPEC)
    assert c.delete("/autotrade/active-spec").json()["active_spec_key"] is None


def test_a_name_that_would_break_a_notification_line_is_rejected(at_client):
    """라벨은 알림 한 줄에 실린다 — 줄바꿈이 들어오면 문장이 갈라진다."""
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec", params={"canvas_key": "user/a\nb"}, json=_VALID_SPEC
    )
    assert r.status_code == 422, r.text
    # 이름 때문에 거부된 활성화는 **아무것도 활성화하지 않는다**.
    assert c.get("/autotrade/status").json()["has_active_spec"] is False


def test_an_overlong_name_is_rejected_not_silently_truncated(at_client):
    c, _, _ = at_client
    r = c.put(
        "/autotrade/active-spec", params={"canvas_key": "user/" + "x" * 300},
        json=_VALID_SPEC,
    )
    assert r.status_code == 422, r.text
    assert c.get("/autotrade/status").json()["has_active_spec"] is False


def test_an_existing_active_spec_without_a_name_is_not_forced_to_migrate(at_client):
    """이 필드가 생기기 전에 활성화된 스펙은 이름만 모른 채 그대로 돈다."""
    c, settings, _ = at_client
    settings.set("active_autotrade_spec", _VALID_SPEC)
    s = c.get("/autotrade/status").json()
    assert s["has_active_spec"] is True and s["active"] is True
    assert s["active_spec_key"] is None
