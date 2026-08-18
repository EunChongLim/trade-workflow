"""거래 평면 소유자 전용 (이슈 15 A·B·C항).

PRD가 그은 경계의 나머지 절반: 분석 평면은 사용자별로 갈렸고(이슈 14), 거래
평면은 **소유자 전용**이어야 한다. 여기서 지키는 것은 세 가지다.

1. `/autotrade/*` 전 라우트 — 게이트(경로) + 라우터(`require_owner`) 두 겹.
   두 겹 각각을 따로 증명한다: 게이트는 실제 경로로, 라우터는 **경로를 옮겨
   마운트해** 게이트 규칙이 빗나가게 만든 뒤에도 403이 나는지로.
2. 이슈 13이 못 붙인 `claude-auth` 세 경로의 라우터 레벨 짝.
3. Trade 노드 실행 모드 — 멤버는 `실테스트`를 REST로도 WS로도 시작할 수 없고,
   `백테스트`는 **제한 없이** 돈다(과잉 차단은 분석 평면을 망친다).
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ..conftest import scoped_app
from swing_trader.accounts.gate import AuthGateMiddleware
from swing_trader.api.autotrade import owner_router as autotrade_owner_router
from swing_trader.api.autotrade import router as autotrade_router
from swing_trader.api.chat import owner_router as chat_owner_router
from swing_trader.api.pipeline import owner_only_violation_message
from swing_trader.data_sources import DataSource
from swing_trader.dependencies import (
    get_data_source,
    get_ledger,
    get_trade_client,
)
from swing_trader.main import app
from swing_trader.nodes import (
    ORDER_PLACING_TRADE_MODES,
    PipelineSpec,
    owner_only_trade_nodes,
)

# ── 스펙 픽스처 ─────────────────────────────────────────────────────────────
# `실테스트`는 주문을 내는 스펙, `백테스트`는 순수 시뮬. 둘 다 최소 형태.

PAPER_SPEC = {
    "nodes": [
        {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
        {"id": "tr", "type": "trade",
         "params": {"mode": "실테스트", "max_positions": 1, "stop_loss_pct": 0.05}},
    ],
    "edges": [{"source": "src", "target": "tr"}],
}
BACKTEST_SPEC = {
    "nodes": [
        {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
        {
            "id": "bt",
            "type": "trade",
            "params": {
                "mode": "백테스트",
                "start_date": "2026-05-11",
                "end_date": "2026-05-13",
                "max_positions": 1,
                "hold_days": 2,
            },
        },
    ],
    "edges": [{"source": "src", "target": "bt"}],
}


class _StubDataSource(DataSource):
    """백테스트가 실제로 완주하도록 하는 최소 소스 — 3 영업일 일봉."""

    _DATES = [date(2026, 5, 11), date(2026, 5, 12), date(2026, 5, 13)]

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):
        return pd.DataFrame([{"ticker": t, "name": f"stub-{t}"} for t in tickers])

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):
        return [d for d in self._DATES if start <= d <= end]

    def get_ohlcv(self, tickers, start, end):
        rows = [
            {
                "ticker": t,
                "date": pd.Timestamp(d),
                "open": 100,
                "high": 102,
                "low": 98,
                "close": 100,
                "volume": 1000,
            }
            for t in tickers
            for d in self._DATES
            if start <= d <= end
        ]
        return pd.DataFrame(rows)


class _ExplodingTradeClient:
    """주문 경로에 닿는 순간 터진다 — "차단됐다"를 **증명**하는 장치.

    멤버 실행이 막혔다는 것을 상태 코드만으로 보면, 다른 이유로 실패했는데
    막힌 줄 알 수 있다. 이 클라이언트는 KIS 호출이 **한 번이라도** 일어나면
    테스트를 실패시킨다 — 실 계좌 대신 놓는 fake이자 감시자다.
    """

    def inquire_balance(self):
        raise AssertionError("멤버 실행이 KIS 잔고 조회까지 도달했다 — 차단 실패")

    def order_cash(self, *a, **k):  # pragma: no cover - 위에서 이미 터진다
        raise AssertionError("멤버 실행이 주문까지 도달했다 — 차단 실패")


@pytest.fixture
def guarded_client(client, tmp_path):
    """실행 경로에 stub 데이터 소스 + 폭발형 주문 클라이언트를 꽂은 클라이언트."""
    from swing_trader.autotrade.ledger import PaperLedger

    app.dependency_overrides[get_data_source] = lambda: _StubDataSource()
    app.dependency_overrides[get_trade_client] = lambda: _ExplodingTradeClient()
    app.dependency_overrides[get_ledger] = lambda: PaperLedger(tmp_path / "ledger.db")
    app.state.data_source = _StubDataSource()
    app.state.trade_client = _ExplodingTradeClient()
    yield client
    app.dependency_overrides.clear()


# ── A. 자동매매 API 소유자 전용 ─────────────────────────────────────────────


def _autotrade_routes() -> list[tuple[str, str]]:
    found = []
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/autotrade"):
            for method in sorted(route.methods or set()):
                if method != "OPTIONS":
                    found.append((method, route.path))
    return sorted(set(found))


def test_the_autotrade_enumeration_is_not_empty():
    """순회가 조용히 비면 아래 전수 검사가 무의미해진다."""
    assert len(_autotrade_routes()) >= 7, _autotrade_routes()


def test_every_autotrade_route_rejects_members(as_member):
    member = as_member(TestClient(app))
    leaks = []
    for method, path in _autotrade_routes():
        res = member.request(method, path, json={"nodes": [], "edges": []})
        if res.status_code != 403:
            leaks.append(f"{method} {path} → {res.status_code}")
    assert leaks == [], "멤버가 자동매매에 접근한다:\n" + "\n".join(leaks)


def test_every_autotrade_route_rejects_anonymous(anonymous):
    anon = anonymous(TestClient(app))
    for method, path in _autotrade_routes():
        res = anon.request(method, path, json={"nodes": [], "edges": []})
        assert res.status_code == 401, f"{method} {path} → {res.status_code}"


def test_all_autotrade_routes_live_on_the_owner_router():
    """`router`에 직접 단 자동매매 라우트가 하나라도 생기면 여기서 잡는다.

    라우터 레벨 방어선은 "새 라우트를 owner_router에 다는 규율"이 있어야
    유지된다. 규율을 테스트가 대신 지킨다.
    """
    on_owner = {
        (m, r.path)
        for r in autotrade_owner_router.routes
        if isinstance(r, APIRoute)
        for m in (r.methods or set())
        if m != "OPTIONS"
    }
    assert set(_autotrade_routes()) == on_owner


def test_router_level_guard_survives_a_path_change(tmp_path, as_member):
    """게이트의 경로 규칙이 **빗나가도** 멤버는 막힌다 (스펙 A항의 요점).

    자동매매 라우터를 `/autotrade`가 아닌 곳에 마운트하면 게이트의
    `OWNER_ONLY_PATH_PREFIXES`는 아무것도 하지 않는다. 그 상태에서 403이
    나오면 그건 오직 라우터 레벨 `require_owner` 때문이다.
    """

    moved, _ = scoped_app(autotrade_router, root=tmp_path)
    # 게이트 규칙이 정말 빗나가는지부터 확인 — 아니면 이 테스트는 가짜다.
    from swing_trader.accounts.gate import AuthGateMiddleware as _Gate

    assert not _Gate._is_owner_only("GET", "/relocated/autotrade/status")

    relocated = FastAPI()
    relocated.include_router(autotrade_router, prefix="/relocated")
    relocated.add_middleware(AuthGateMiddleware)
    relocated.state.accounts = moved.state.accounts
    relocated.state.user_stores = moved.state.user_stores

    member = as_member(TestClient(relocated))
    assert member.get("/relocated/autotrade/status").status_code == 403


# ── B. claude-auth 세 경로의 라우터 레벨 짝 ─────────────────────────────────


def test_claude_auth_owner_routes_are_exactly_the_three_documented():
    on_owner = {
        (m, r.path)
        for r in chat_owner_router.routes
        if isinstance(r, APIRoute)
        for m in (r.methods or set())
        if m != "OPTIONS"
    }
    assert on_owner == {
        ("POST", "/chat/claude-auth/token"),
        ("DELETE", "/chat/claude-auth/token"),
        ("POST", "/chat/claude-auth/open-login"),
    }


def test_claude_auth_router_guard_survives_a_path_change(tmp_path, as_member):
    base, _ = scoped_app(chat_owner_router, root=tmp_path)
    relocated = FastAPI()
    relocated.include_router(chat_owner_router, prefix="/relocated")
    relocated.add_middleware(AuthGateMiddleware)
    relocated.state.accounts = base.state.accounts
    relocated.state.user_stores = base.state.user_stores

    member = as_member(TestClient(relocated))
    assert member.post("/relocated/chat/claude-auth/open-login", json={}).status_code == 403
    assert member.post("/relocated/chat/claude-auth/token", json={"token": "x"}).status_code == 403
    assert member.delete("/relocated/chat/claude-auth/token").status_code == 403


def test_claude_auth_status_and_verify_stay_open_to_members(as_member):
    """조회·검증까지 잠그지 않는다 — 멤버도 "AI가 왜 안 되는지"는 봐야 한다."""
    member = as_member(TestClient(app))
    assert member.get("/chat/claude-auth/status").status_code != 403


# ── C. Trade 노드 실행 모드 판정 (순수 함수) ────────────────────────────────


def test_order_placing_modes_are_exactly_two():
    """`백테스트`가 여기 끼면 분석 평면이 통째로 막힌다 — 상수를 못 박는다."""
    assert ORDER_PLACING_TRADE_MODES == frozenset({"실테스트", "실운영"})


def test_owner_only_trade_nodes_finds_paper_and_live_but_not_backtest():
    assert [v.mode for v in owner_only_trade_nodes(PipelineSpec(**PAPER_SPEC))] == ["실테스트"]
    assert owner_only_trade_nodes(PipelineSpec(**BACKTEST_SPEC)) == []


def test_mode_defaults_to_backtest_when_absent():
    spec = PipelineSpec(nodes=[{"id": "tr", "type": "trade", "params": {}}], edges=[])
    assert owner_only_trade_nodes(spec) == []


def test_a_bypassed_paper_node_is_still_owner_only():
    """우회 표시로 판정을 빠져나가지 못한다 — 해제는 한 비트다."""
    spec = PipelineSpec(
        nodes=[{"id": "tr", "type": "trade", "params": {"mode": "실테스트"}, "disabled": True}],
        edges=[],
    )
    assert [v.node_id for v in owner_only_trade_nodes(spec)] == ["tr"]


def test_owner_sees_no_violation_even_for_live_mode():
    """`실운영`의 전원 차단은 ADR 0006(노드)의 몫 — 여기서 겹치지 않는다."""
    spec = PipelineSpec(
        nodes=[{"id": "tr", "type": "trade", "params": {"mode": "실운영"}}], edges=[]
    )
    assert owner_only_violation_message(spec, is_owner=True) is None
    assert owner_only_violation_message(spec, is_owner=False) is not None


def test_violation_message_names_the_node_and_the_way_out():
    msg = owner_only_violation_message(PipelineSpec(**PAPER_SPEC), is_owner=False)
    assert "tr" in msg and "실테스트" in msg and "백테스트" in msg


# ── C. REST 경로 ────────────────────────────────────────────────────────────


def test_rest_run_blocks_member_paper_spec(guarded_client, as_member):
    member = as_member(TestClient(app))
    res = member.post("/pipeline/run", json=PAPER_SPEC)
    assert res.status_code == 403, res.text
    assert "소유자" in res.json()["detail"]


def test_rest_run_records_nothing_when_blocked(guarded_client, as_member, member_stores):
    """실행 **전에** 거부 — 실행 이력에 흔적이 남지 않는다."""
    assert member_stores.run_history.latest() is None
    as_member(TestClient(app)).post("/pipeline/run", json=PAPER_SPEC)
    assert member_stores.run_history.latest() is None


def test_rest_run_allows_member_backtest(guarded_client, as_member):
    """분석 평면은 열려 있다 — 이 이슈가 망치면 안 되는 것."""
    res = as_member(TestClient(app)).post("/pipeline/run", json=BACKTEST_SPEC)
    assert res.status_code == 200, res.text


def test_rest_run_lets_owner_through_the_owner_gate(guarded_client):
    """소유자는 403이 아니다 — 그 뒤 실패하더라도 사유가 "소유자 전용"은 아니다."""
    res = TestClient(app).post("/pipeline/run", json=PAPER_SPEC)
    assert res.status_code != 403, res.text


# ── C. WebSocket 경로 ───────────────────────────────────────────────────────


def test_ws_run_blocks_member_paper_spec(guarded_client, as_member):
    member = as_member(TestClient(app))
    with member.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": PAPER_SPEC})
        event = ws.receive_json()
    assert event["type"] == "fatal"
    assert "소유자" in event["message"]


def test_ws_run_allows_member_backtest(guarded_client, as_member):
    member = as_member(TestClient(app))
    with member.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": BACKTEST_SPEC})
        types = []
        while True:
            event = ws.receive_json()
            types.append(event["type"])
            if event["type"] in ("done", "fatal", "cancelled"):
                break
    assert types[-1] == "done", types


def test_ws_and_rest_share_one_verdict(guarded_client, as_member):
    """두 경로가 **같은 판정 함수**를 쓴다는 것을 사유 문자열로 확인한다."""
    member = as_member(TestClient(app))
    rest = member.post("/pipeline/run", json=PAPER_SPEC).json()["detail"]
    with member.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": PAPER_SPEC})
        via_ws = ws.receive_json()["message"]
    assert rest == via_ws


# ── C. 노드 안의 마지막 방어선 ──────────────────────────────────────────────


def test_trade_node_refuses_paper_mode_for_a_member_actor():
    """API를 거치지 않는 새 실행 경로가 생겨도 계좌에 닿으려면 여기를 지난다."""
    from swing_trader.nodes import ExecutionContext, NodeContractError, Pipeline
    from swing_trader.nodes.library import register_all_nodes
    from swing_trader.nodes.registry import clear_registry

    clear_registry()
    register_all_nodes()
    try:
        pipeline = Pipeline(PipelineSpec(**PAPER_SPEC))
        with pytest.raises(NodeContractError) as exc:
            pipeline.run(
                ExecutionContext(
                    trade_client=_ExplodingTradeClient(),
                    ledger=object(),
                    actor_is_owner=False,
                )
            )
        assert "소유자" in str(exc.value)
    finally:
        clear_registry()


def test_trade_node_allows_paper_mode_when_actor_is_unknown(tmp_path):
    """`None`(스케줄러·스크립트)은 예전 동작 그대로 — 조용히 막히면 안 된다.

    "막히지 않는다"의 증거는 **주문 클라이언트까지 도달했다**는 것이다.
    """
    from swing_trader.nodes import ExecutionContext, Pipeline
    from swing_trader.nodes.library import register_all_nodes
    from swing_trader.nodes.registry import clear_registry

    clear_registry()
    register_all_nodes()
    try:
        pipeline = Pipeline(PipelineSpec(**PAPER_SPEC))
        # 노드 엔진이 예외를 NodeExecutionError로 감싸므로 사유 문자열로 확인한다.
        with pytest.raises(Exception, match="KIS 잔고 조회까지 도달"):
            pipeline.run(
                ExecutionContext(
                    trade_client=_ExplodingTradeClient(),
                    ledger=_NeverProcessedLedger(),
                    actor_is_owner=None,
                )
            )
    finally:
        clear_registry()


class _NeverProcessedLedger:
    def is_trade_day_processed(self, _d):
        return False


def test_ws_route_still_rejects_unauthenticated(anonymous):
    """가드를 넣으면서 인증 게이트를 밀어내지 않았는지."""
    anon = anonymous(TestClient(app))
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect("/ws/pipeline/run"):
            pass
