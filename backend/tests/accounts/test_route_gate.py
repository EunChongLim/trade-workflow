"""라우트 전수 게이트 — 이 이슈에서 가장 중요한 산출물 (이슈 13 D항).

**손으로 센 목록은 다음에 라우트가 늘면 뚫린다.** 그래서 여기선 라우트를
적지 않는다. ``app.routes``를 **런타임에 순회**해서, 화이트리스트 4개를 뺀
모든 (메서드, 경로) 조합이 미인증에서 401인지 검사한다. 새 라우터를
``include_router`` 하는 순간 이 테스트의 검사 대상이 자동으로 늘어난다.

WebSocket 3개(`/ws/pipeline/run`·`/ws/chat`·`/ws/workspaces`)도 같은 순회에
들어간다 — ``APIWebSocketRoute``까지 훑기 때문이다.

주의: 루트 conftest의 ``logged_in_as_owner``가 모든 TestClient에 세션 쿠키를
붙이므로, 여기서는 ``anonymous``로 쿠키를 비워 "브라우저인데 로그인만 안 한"
상태를 만든다. 픽스처가 게이트를 우회하는 형태로 변질되면 이 파일이 깨진다.
"""

from __future__ import annotations

import re

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from swing_trader.accounts.gate import (
    OWNER_ONLY_PREFIXES,
    OWNER_ONLY_ROUTES,
    PUBLIC_ROUTES,
    WS_METHOD,
)
from swing_trader.main import app

_PARAM = re.compile(r"\{[^}]+\}")


def _concrete(path: str) -> str:
    """경로 템플릿의 ``{param}``을 아무 값으로 채운다.

    게이트는 라우팅 **이전에** 돌기 때문에 값이 유효할 필요가 없다 —
    401이 나야 하므로 핸들러까지 갈 일도 없다.
    """
    return _PARAM.sub("gate-probe", path)


def _walk(routes, prefix: str = ""):
    """라우트 트리를 재귀 순회한다 — ``Mount``(서브앱·StaticFiles) 안까지.

    게이트는 미들웨어라 mount 아래도 이미 덮지만(라우팅 이전에 돌기 때문),
    "전수"라는 이름값을 하려면 열거도 거기까지 가야 한다. 서브앱을 마운트해
    데이터 경로를 늘리는 일은 실제로 일어난다.
    """
    for route in routes:
        if isinstance(route, Mount):
            child = getattr(route, "routes", None)
            if child is None:
                child = getattr(getattr(route, "app", None), "routes", []) or []
            yield from _walk(child, prefix + route.path.rstrip("/"))
            continue
        yield prefix, route


def _http_routes() -> list[tuple[str, str]]:
    """앱에 실제로 등록된 모든 (HTTP 메서드, 경로 템플릿)."""
    found: list[tuple[str, str]] = []
    for prefix, route in _walk(app.routes):
        if isinstance(route, (APIRoute, Route)):
            for method in sorted(route.methods or set()):
                if method == "OPTIONS":
                    continue  # CORS preflight — 자격도 본문도 없다(게이트가 통과시킴)
                found.append((method, prefix + route.path))
    return sorted(set(found))


def _ws_routes() -> list[str]:
    return sorted(
        {
            prefix + route.path
            for prefix, route in _walk(app.routes)
            if isinstance(route, (APIWebSocketRoute, WebSocketRoute))
        }
    )


# ── 순회 자체가 살아 있는지 (조용히 빈 루프가 되면 이 게이트는 무의미) ──


def test_enumeration_actually_finds_the_routes():
    http = _http_routes()
    ws = _ws_routes()
    assert len(http) > 25, f"HTTP 라우트 순회가 비었다: {http}"
    assert set(ws) == {"/ws/pipeline/run", "/ws/chat", "/ws/workspaces"}, ws
    # 감사(multiuser-audit.md §1.4)가 지목한 구멍이 순회에 들어와 있어야 한다
    assert ("POST", "/chat/claude-auth/open-login") in http
    assert ("GET", "/run-history/{run_id}") in http
    # FastAPI 기본 문서 라우트도 예외가 아니다
    assert ("GET", "/openapi.json") in http


# ── 전수 검사 ──


def test_every_http_route_rejects_unauthenticated_requests(anonymous):
    client = anonymous(TestClient(app))
    leaks: list[str] = []
    for method, template in _http_routes():
        if (method, template) in PUBLIC_ROUTES:
            continue
        res = client.request(method, _concrete(template), json={})
        if res.status_code != 401:
            leaks.append(f"{method} {template} → {res.status_code}")
    assert leaks == [], "미인증으로 뚫리는 라우트:\n" + "\n".join(leaks)


def test_every_websocket_route_rejects_unauthenticated_handshakes(anonymous):
    client = anonymous(TestClient(app))
    leaks: list[str] = []
    for path in _ws_routes():
        try:
            with client.websocket_connect(path):
                leaks.append(f"{path} → 연결 수립됨")
        except WebSocketDisconnect as exc:
            if exc.code != 1008:
                leaks.append(f"{path} → close code {exc.code} (1008 기대)")
    assert leaks == [], "미인증으로 뚫리는 WS:\n" + "\n".join(leaks)


def test_public_routes_are_exactly_the_four_documented_exceptions():
    """화이트리스트가 조용히 늘어나는 것을 막는다.

    스펙: "예외는 로그인·부트스트랩·헬스체크뿐". ``/auth/state``가 하나 더 있는
    이유는 로그인 화면이 "부트스트랩인가 로그인인가"를 알아야 그려지기 때문이고,
    그 응답에는 데이터가 없다(불리언 2개 + 자기 자신의 사용자 정보).
    """
    assert PUBLIC_ROUTES == frozenset(
        {
            ("GET", "/health"),
            ("HEAD", "/health"),  # Starlette이 GET에 자동 추가 — 헬스체크 도구 호환
            ("GET", "/auth/state"),
            ("POST", "/auth/bootstrap"),
            ("POST", "/auth/login"),
        }
    )


def test_public_routes_are_reachable_without_a_session(anonymous):
    client = anonymous(TestClient(app))
    for method, path in sorted(PUBLIC_ROUTES):
        res = client.request(method, path, json={})
        assert res.status_code != 401, f"{method} {path} → 401 (공개여야 함)"
    # HEAD /health: 게이트는 통과시킨다(401 아님). 라우트가 GET 전용이라 라우팅이
    # 405로 답하는 건 게이트 밖의 일 — 헬스체크 도구가 "인증 필요"로 오해하지
    # 않는 것이 여기서 보장하려는 바다.
    assert anonymous(TestClient(app)).head("/health").status_code == 405


def test_whitelisted_paths_all_exist_as_real_routes():
    """오타난 화이트리스트 항목이 조용히 남아 있지 않게."""
    registered = set(_http_routes())
    for method, path in PUBLIC_ROUTES | OWNER_ONLY_ROUTES:
        # HEAD는 GET 라우트의 짝이라 별도 등록이 없다 — GET으로 대조한다.
        probe = ("GET", path) if method == "HEAD" else (method, path)
        assert probe in registered, f"등록되지 않은 경로가 화이트리스트에 있다: {method} {path}"
    for method, prefix in OWNER_ONLY_PREFIXES:
        assert any(
            m == method and p.startswith(prefix) for m, p in registered
        ), f"등록되지 않은 소유자 전용 접두사: {method} {prefix}"


# ── 픽스처가 우회가 아니라는 증거 ──


def test_the_login_fixture_is_a_real_session_not_a_bypass():
    """같은 클라이언트에서 쿠키만 빼면 즉시 401 — 게이트는 항상 돌고 있다."""
    client = TestClient(app)
    assert client.get("/nodes").status_code == 200
    client.cookies.clear()
    assert client.get("/nodes").status_code == 401


def test_invalid_and_expired_tokens_are_rejected(auth_accounts):
    from swing_trader.accounts.sessions import SESSION_COOKIE_NAME

    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE_NAME, "not-a-real-token")
    assert client.get("/nodes").status_code == 401

    revoked, _ = auth_accounts.service.login("testmember", "test-password-1234")
    auth_accounts.service.logout(revoked)
    client.cookies.set(SESSION_COOKIE_NAME, revoked)
    assert client.get("/nodes").status_code == 401


def test_authenticated_owner_reaches_routes_that_anonymous_cannot():
    client = TestClient(app)
    assert client.get("/nodes").status_code == 200
    assert client.get("/auth/me").json()["role"] == "owner"


# ── 소유자 전용 (감사 §1.4 구멍 1) ──


def test_open_login_is_owner_only(as_member):
    """서버 데스크톱에 콘솔 창을 띄우는 경로 — 멤버는 403, 미인증은 401."""
    member = as_member(TestClient(app))
    assert member.post("/chat/claude-auth/open-login").status_code == 403

    anon = TestClient(app)
    anon.cookies.clear()
    assert anon.post("/chat/claude-auth/open-login").status_code == 401


def test_user_management_is_owner_only(as_member):
    member = as_member(TestClient(app))
    assert member.get("/auth/users").status_code == 403
    assert member.post("/auth/users", json={"username": "x", "password": "y"}).status_code == 403
    assert member.delete("/auth/users/testowner").status_code == 403
    assert member.patch("/auth/users/testowner", json={"disabled": True}).status_code == 403


def test_member_still_reaches_ordinary_routes(as_member):
    member = as_member(TestClient(app))
    assert member.get("/nodes").status_code == 200
    assert member.get("/auth/me").json()["role"] == "member"


# ── CSRF (Origin 검증) ──


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_cross_site_origin_is_rejected_on_state_changing_requests(method):
    client = TestClient(app)
    res = client.request(
        method, "/settings", json={}, headers={"origin": "https://evil.example"}
    )
    assert res.status_code == 403
    assert res.json()["code"] == "bad_origin"


def test_cross_site_origin_is_rejected_on_websocket_handshake():
    client = TestClient(app)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            "/ws/workspaces?prefix=user", headers={"origin": "https://evil.example"}
        ):
            pass
    assert exc.value.code == 1008


def test_safe_methods_are_not_blocked_by_origin():
    """GET은 상태를 바꾸지 않는다 — Origin이 낯설어도 세션 판정만 한다."""
    client = TestClient(app)
    assert client.get("/nodes", headers={"origin": "https://evil.example"}).status_code == 200


def test_loopback_origins_on_other_ports_are_allowed():
    """run.ps1 -FrontendPort로 포트가 바뀌어도 동작해야 한다."""
    from tests.conftest import TEST_OWNER_USERNAME, TEST_PASSWORD

    client = TestClient(app)
    res = client.post(
        "/auth/login",
        json={"username": TEST_OWNER_USERNAME, "password": TEST_PASSWORD},
        headers={"origin": "http://127.0.0.1:5199"},
    )
    assert res.status_code == 200


def test_ws_method_marker_is_used_consistently():
    assert WS_METHOD not in {m for m, _ in _http_routes()}


# ── root_path (서브패스 배포) 회귀 ──
#
# 보안 리뷰에서 실제로 샌 자리다. 게이트가 ``scope["path"]`` 원문으로 소유자 전용을
# 대조하던 시절, 리버스 프록시 뒤 ``root_path="/app"``에서는 경로가 ``/app/auth/users``가
# 되어 목록에 매칭되지 않았고 **멤버가 사용자 목록을 전량 읽었다**(200).
# 인증은 fail-closed인데 인가만 fail-open이 되는 최악의 비대칭이라 여기서 못 박는다.

ROOT_PATH = "/app"


def _rooted(**kw) -> TestClient:
    return TestClient(app, root_path=ROOT_PATH, **kw)


def test_root_path_still_rejects_unauthenticated_requests(anonymous):
    client = anonymous(_rooted())
    for method, template in _http_routes():
        if (method, template) in PUBLIC_ROUTES:
            continue
        res = client.request(method, ROOT_PATH + _concrete(template), json={})
        assert res.status_code == 401, f"{method} {ROOT_PATH}{template} → {res.status_code}"


def test_root_path_public_routes_stay_public(anonymous):
    client = anonymous(_rooted())
    assert client.get(ROOT_PATH + "/health").status_code == 200
    assert client.get(ROOT_PATH + "/auth/state").status_code == 200


def test_root_path_owner_only_is_not_fail_open_for_members(as_member):
    """서브패스 아래에서도 멤버는 소유자 전용 경로에 못 들어간다."""
    member = as_member(_rooted())
    leaks: list[str] = []
    for method, template in sorted(OWNER_ONLY_ROUTES):
        res = member.request(method, ROOT_PATH + _concrete(template), json={})
        if res.status_code != 403:
            leaks.append(f"{method} {template} → {res.status_code}")
    for method, prefix in OWNER_ONLY_PREFIXES:
        res = member.request(method, ROOT_PATH + prefix + "testowner", json={})
        if res.status_code != 403:
            leaks.append(f"{method} {prefix}* → {res.status_code}")
    assert leaks == [], "root_path 아래에서 소유자 전용이 뚫린다:\n" + "\n".join(leaks)


def test_root_path_owner_still_gets_through():
    owner = _rooted()
    assert owner.get(ROOT_PATH + "/auth/users").status_code == 200
    assert owner.get(ROOT_PATH + "/nodes").status_code == 200


def test_user_listing_does_not_leak_to_members_under_root_path(as_member):
    """리뷰가 실측한 정확한 유출 경로 — 사용자 목록 전량."""
    member = as_member(_rooted())
    res = member.get(ROOT_PATH + "/auth/users")
    assert res.status_code == 403
    assert "testmember" not in res.text


# ── 인가의 2차 방어선 (라우터 의존성) ──


def test_owner_only_is_enforced_by_the_router_not_only_by_the_path_list(as_member):
    """게이트의 경로 목록을 비워도 라우터가 막는다 — 경로가 옮겨져도 따라온다.

    ``require_owner``가 배선되지 않으면(= 게이트 목록이 유일한 방어면) 이 테스트가
    200을 받고 깨진다.
    """
    import swing_trader.accounts.gate as gate

    original_routes, original_prefixes = gate.OWNER_ONLY_ROUTES, gate.OWNER_ONLY_PREFIXES
    gate.OWNER_ONLY_ROUTES = frozenset()
    gate.OWNER_ONLY_PREFIXES = ()
    try:
        member = as_member(TestClient(app))
        assert member.get("/auth/users").status_code == 403
        assert member.post("/auth/users", json={"username": "x", "password": "yyyyyyyy"}).status_code == 403
        assert member.delete("/auth/users/testowner").status_code == 403
        assert member.patch("/auth/users/testowner", json={"disabled": True}).status_code == 403
    finally:
        gate.OWNER_ONLY_ROUTES = original_routes
        gate.OWNER_ONLY_PREFIXES = original_prefixes


# ── Claude 자격 조작은 소유자 전용 (프로세스 전역 env를 바꾼다) ──


def test_claude_auth_token_write_and_clear_are_owner_only(as_member):
    member = as_member(TestClient(app))
    assert member.post("/chat/claude-auth/token", json={"token": "x"}).status_code == 403
    assert member.delete("/chat/claude-auth/token").status_code == 403


def test_claude_auth_token_routes_are_locked_for_anonymous(anonymous):
    anon = anonymous(TestClient(app))
    assert anon.post("/chat/claude-auth/token", json={"token": "x"}).status_code == 401
    assert anon.delete("/chat/claude-auth/token").status_code == 401
