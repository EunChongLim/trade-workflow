"""조종석 API — 첫 화면이 계좌를 조용히 조회하지 않는다는 것을 못 박는다.

**이 파일이 지키는 계약 셋**

1. ``GET /cockpit/today``는 **KIS를 만지지 않는다.** 폭발형 주문 클라이언트를
   꽂아 두고 GET을 때린다 — 한 번이라도 닿으면 테스트가 실패한다. (상황판이
   첫 화면이 되는 순간, 순진한 구현은 앱을 열 때마다 잔고 조회를 낸다.)
2. 최신값은 ``POST /cockpit/refresh``로만. 그 뒤의 GET은 **저장된 스냅샷**을
   기준 시각과 함께 돌려준다.
3. 거래 평면이라 소유자 전용 — 멤버 403 · 미인증 401.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from swing_trader.autotrade.ledger import PaperLedger
from swing_trader.cockpit.read_model import TOP_NEVER_REFRESHED, TOP_OK
from swing_trader.dependencies import (
    get_data_source,
    get_ledger,
    get_settings,
    get_trade_client,
)
from swing_trader.main import app
from swing_trader.settings import SettingsStore

from ..cockpit.conftest import ExplodingTradeClient, FakeDataSource, FakeTradeClient, paper_spec

SECTIONS = ("account", "positions", "orders_today", "autotrade", "market_gate", "alerts")


@pytest.fixture
def wired(tmp_path):
    """조종석 라우트에 tmp 저장소 + fake 계좌를 꽂는다 (KIS 실호출 경로 없음)."""
    state = {
        "settings": SettingsStore(tmp_path / "settings.json"),
        "ledger": PaperLedger(tmp_path / "ledger.db"),
        "trade_client": FakeTradeClient(
            held=[{"ticker": "005930", "qty": 3, "avg_price": 71000.0}]
        ),
        "data_source": FakeDataSource(
            closes={"005930": 72500.0}, names={"005930": "삼성전자"}
        ),
    }
    app.dependency_overrides[get_settings] = lambda: state["settings"]
    app.dependency_overrides[get_ledger] = lambda: state["ledger"]
    app.dependency_overrides[get_trade_client] = lambda: state["trade_client"]
    app.dependency_overrides[get_data_source] = lambda: state["data_source"]
    yield state
    app.dependency_overrides.clear()


# ── 1. 첫 화면은 계좌를 조회하지 않는다 ────────────────────────────────────


def test_reading_the_cockpit_never_touches_kis(wired):
    """폭발형 클라이언트 — GET이 계좌에 닿으면 여기서 터진다."""
    wired["trade_client"] = ExplodingTradeClient()
    app.dependency_overrides[get_trade_client] = lambda: wired["trade_client"]
    res = TestClient(app).get("/cockpit/today")
    assert res.status_code == 200, res.text


def test_a_fresh_install_says_it_has_never_looked(wired):
    body = TestClient(app).get("/cockpit/today").json()
    assert body["status"] == TOP_NEVER_REFRESHED
    assert body["as_of"] is None
    assert body["account"]["status"] == "unknown"
    assert body["account"]["cash"] is None


def test_repeated_reads_do_not_add_a_single_balance_call(wired):
    client = TestClient(app)
    for _ in range(3):
        assert client.get("/cockpit/today").status_code == 200
    assert wired["trade_client"].balance_calls == 0


# ── 2. 최신값은 명시적 갱신으로만 ───────────────────────────────────────────


def test_refresh_is_the_only_path_that_reads_the_account(wired):
    client = TestClient(app)
    body = client.post("/cockpit/refresh").json()
    assert wired["trade_client"].balance_calls > 0
    assert body["status"] == TOP_OK
    assert body["account"]["cash"] == 9_500_000.0
    assert body["positions"]["items"][0]["name"] == "삼성전자"


def test_a_refreshed_snapshot_survives_into_the_next_read(wired):
    client = TestClient(app)
    refreshed = client.post("/cockpit/refresh").json()
    calls_after_refresh = wired["trade_client"].balance_calls

    body = client.get("/cockpit/today").json()
    assert body["as_of"] == refreshed["as_of"]
    assert body["account"]["cash"] == 9_500_000.0
    assert wired["trade_client"].balance_calls == calls_after_refresh  # 새 조회 0


def test_the_snapshot_reports_when_it_was_taken(wired):
    body = TestClient(app).post("/cockpit/refresh").json()
    assert body["as_of"] is not None
    assert body["account"]["as_of"] == body["as_of"]


def test_exit_levels_follow_the_active_spec(wired):
    """무인에서 청산하는 것은 노드가 아니라 Trade 파라미터다."""
    from swing_trader.autotrade.scheduler import AutotradeStore

    AutotradeStore(wired["settings"]).set_active_spec(
        paper_spec(stop_loss_pct=0.05, take_profit_pct=0.05)
    )
    body = TestClient(app).post("/cockpit/refresh").json()
    levels = body["positions"]["items"][0]["exit_levels"]
    assert levels == {"stop_loss": 67450.0, "take_profit": 74550.0}


def test_the_cockpit_names_the_strategy_that_is_actually_running(wired):
    """"지금 무슨 전략이 도는가" — 활성화 시점의 캔버스 키를 그대로 말한다."""
    from swing_trader.autotrade.scheduler import AutotradeStore

    AutotradeStore(wired["settings"]).set_active_spec(
        paper_spec(stop_loss_pct=0.05), canvas_key="user/jeonhwang-v1"
    )
    autotrade = TestClient(app).get("/cockpit/today").json()["autotrade"]
    assert autotrade["active_spec"] == "user/jeonhwang-v1"
    # 이름만으로는 "지금 캔버스"와 "도는 사본"을 가릴 수 없다.
    assert autotrade["active_spec_activated_at"] is not None


def test_an_active_spec_activated_without_a_name_is_not_given_one(wired):
    """이름을 받기 전에 활성화된 스펙 — 마이그레이션을 강요하지 않는다."""
    from swing_trader.autotrade.scheduler import AutotradeStore

    AutotradeStore(wired["settings"]).set_active_spec(paper_spec(stop_loss_pct=0.05))
    autotrade = TestClient(app).get("/cockpit/today").json()["autotrade"]
    assert autotrade["active_spec"] is None
    assert autotrade["active_spec_node_count"] == 2  # 아는 사실은 남는다


def test_a_missing_trade_client_fails_only_the_account_sections(wired):
    """부분 성공 — 계좌를 못 봐도 원장·상태·알림은 답한다."""
    app.dependency_overrides[get_trade_client] = lambda: None
    body = TestClient(app).post("/cockpit/refresh").json()
    assert body["account"]["status"] == "error"
    assert body["positions"]["status"] == "error"
    assert body["orders_today"]["status"] == "ok"
    assert body["autotrade"]["status"] == "ok"
    assert body["alerts"]["status"] == "ok"


def test_every_section_answers_with_its_own_status(wired):
    body = TestClient(app).get("/cockpit/today").json()
    for key in SECTIONS:
        assert body[key]["status"] in ("ok", "error", "unknown"), key


def test_holding_nothing_is_not_the_same_as_failing_to_look(wired):
    wired["trade_client"] = FakeTradeClient(held=[])
    app.dependency_overrides[get_trade_client] = lambda: wired["trade_client"]
    empty = TestClient(app).post("/cockpit/refresh").json()["positions"]

    app.dependency_overrides[get_trade_client] = lambda: None
    failed = TestClient(app).post("/cockpit/refresh").json()["positions"]

    assert empty["status"] == "ok" and empty["items"] == [] and empty["error"] is None
    assert failed["status"] == "error" and failed["error"] is not None


# ── 3. 거래 평면 = 소유자 전용 ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/cockpit/today"), ("POST", "/cockpit/refresh")],
)
def test_members_cannot_reach_the_cockpit(wired, as_member, method, path):
    member = as_member(TestClient(app))
    assert member.request(method, path).status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/cockpit/today"), ("POST", "/cockpit/refresh")],
)
def test_anonymous_requests_are_rejected(wired, anonymous, method, path):
    anon = anonymous(TestClient(app))
    assert anon.request(method, path).status_code == 401


def test_all_cockpit_routes_live_on_the_owner_router():
    """새 조종석 라우트를 열린 라우터에 다는 실수를 여기서 잡는다."""
    from fastapi.routing import APIRoute

    from swing_trader.api.cockpit import owner_router

    registered = {
        (m, r.path)
        for r in app.routes
        if isinstance(r, APIRoute) and r.path.startswith("/cockpit")
        for m in (r.methods or set())
        if m != "OPTIONS"
    }
    on_owner = {
        (m, r.path)
        for r in owner_router.routes
        if isinstance(r, APIRoute)
        for m in (r.methods or set())
        if m != "OPTIONS"
    }
    assert registered and registered == on_owner


def test_the_gate_locks_the_cockpit_subtree_by_path():
    """라우터 가드와 경로 게이트 두 겹 — 자동매매와 같은 규약."""
    from swing_trader.accounts.gate import AuthGateMiddleware

    assert AuthGateMiddleware._is_owner_only("GET", "/cockpit/today")
    assert AuthGateMiddleware._is_owner_only("POST", "/cockpit/refresh")
