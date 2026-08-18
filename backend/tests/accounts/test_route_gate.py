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
    PUBLIC_STATIC_METHODS,
    WS_METHOD,
    backend_owned_segments,
    is_public_static,
    is_same_origin,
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


def _is_static_exception(method: str, template: str) -> bool:
    """이 (메서드, 경로 템플릿)이 정적 프론트 공개 예외에 해당하는가 (이슈 17 A항).

    전수 검사에서 건너뛰는 유일한 근거를 **게이트 자신의 판정 함수**로 삼는다 —
    테스트가 따로 목록을 들면 둘이 어긋나는 순간 검사가 거짓말을 시작한다.
    """
    return is_public_static(method, _concrete(template), app)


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
        if _is_static_exception(method, template):
            continue  # 프론트 번들 — 아래 정적 예외 절이 별도로 못 박는다
        res = client.request(method, _concrete(template), json={})
        if res.status_code != 401:
            leaks.append(f"{method} {template} → {res.status_code}")
    assert leaks == [], "미인증으로 뚫리는 라우트:\n" + "\n".join(leaks)


def test_every_http_route_rejects_unauthenticated_requests_under_api_prefix(anonymous):
    """프로덕션 단일 오리진의 ``/api`` 접두사가 **게이트 우회로가 아니다** (이슈 17 A항).

    프론트는 REST를 ``/api/...``로 부른다. 개발 모드는 Vite 프록시가 접두사를 떼고,
    프로덕션은 ``ApiPrefixMiddleware``가 같은 일을 한다. 그 재작성이 게이트보다
    바깥에서 일어나지 않으면 게이트가 낯선 경로를 보게 되고, 인가 판정이
    fail-open 된다. 그래서 **두 번째 URL 표면 전체**를 같은 기준으로 훑는다.
    """
    client = anonymous(TestClient(app))
    leaks: list[str] = []
    for method, template in _http_routes():
        if (method, template) in PUBLIC_ROUTES:
            continue
        if _is_static_exception(method, template):
            continue
        res = client.request(method, "/api" + _concrete(template), json={})
        if res.status_code != 401:
            leaks.append(f"{method} /api{template} → {res.status_code}")
    assert leaks == [], "/api 접두사로 뚫리는 라우트:\n" + "\n".join(leaks)


def test_api_prefix_owner_only_is_not_fail_open_for_members(as_member):
    """``/api/auth/users``도 소유자 전용이다 — 접두사가 인가를 흐리지 않는다."""
    member = as_member(TestClient(app))
    leaks: list[str] = []
    for method, template in sorted(OWNER_ONLY_ROUTES):
        res = member.request(method, "/api" + _concrete(template), json={})
        if res.status_code != 403:
            leaks.append(f"{method} /api{template} → {res.status_code}")
    for method, prefix in OWNER_ONLY_PREFIXES:
        res = member.request(method, "/api" + prefix + "testowner", json={})
        if res.status_code != 403:
            leaks.append(f"{method} /api{prefix}* → {res.status_code}")
    assert leaks == [], "/api 아래에서 소유자 전용이 뚫린다:\n" + "\n".join(leaks)


def test_api_prefix_is_stripped_only_once(anonymous):
    """``/api``는 **한 번만** 벗겨진다 — 겹쳐 써서 백엔드에 닿을 수 없다."""
    client = anonymous(TestClient(app))
    assert client.get("/api/health").json() == {"status": "ok"}
    # 두 번 겹치면 ``/api/health``가 남고, 그건 백엔드가 소유하지 않은 경로라
    # SPA 셸(또는 빌드 없음 404)로 떨어질 뿐 헬스체크 응답이 나오지 않는다.
    assert '"status"' not in client.get("/api/api/health").text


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
    # HEAD /health: 게이트만 열어 두면 부족하다. FastAPI의 ``APIRoute``는
    # Starlette과 달리 GET에 HEAD를 자동으로 붙이지 않아 예전에는 405였고,
    # HEAD로 찌르는 헬스체크 도구에는 여전히 실패로 보였다 (이슈 17 리뷰 N-2).
    assert anonymous(TestClient(app)).head("/health").status_code == 200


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


# ── 정적 프론트 공개 예외 (이슈 17 A항) ────────────────────────────────────
#
# 화이트리스트를 **넓히는** 변경이라 여기가 이 이슈에서 가장 조심할 자리다.
# 아래 테스트들이 못 박는 것:
#   1. 예외는 GET/HEAD 뿐이다.
#   2. 예외는 프론트를 실제로 서빙하도록 배선된 앱에서만 존재한다.
#   3. **등록된 어떤 백엔드 라우트도 예외에 걸리지 않는다** — 손으로 센 목록이
#      아니라 ``app.routes`` 순회로 증명한다. 새 라우터가 늘면 자동으로 따라온다.
#   4. 정적 서빙이 파일 읽기 프리미티브가 되지 않는다(경로 탈출 차단).


def test_static_exception_never_covers_a_registered_backend_route():
    """SPA 폴백이 백엔드 라우트를 가로채지 못한다 — 전 라우트 순회로 증명.

    이 파일의 전수 검사가 정적 예외를 이유로 라우트를 건너뛰기 때문에, 예외가
    넓어지면 검사 자체가 조용히 무력해진다. 그래서 "예외에 걸리는 백엔드 라우트는
    한 건도 없다"를 여기서 독립적으로 단언한다.
    """
    static_fallback = "/{spa_path:path}"
    leaks: list[str] = []
    for method, template in _http_routes():
        if template == static_fallback:
            continue  # 폴백 자기 자신
        if is_public_static(method, _concrete(template), app):
            leaks.append(f"{method} {template}")
    assert leaks == [], "정적 예외가 백엔드 라우트를 삼킨다:\n" + "\n".join(leaks)


def test_static_exception_is_safe_methods_only():
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        assert not is_public_static(method, "/index.html", app)
    assert PUBLIC_STATIC_METHODS == frozenset({"GET", "HEAD"})


def test_static_exception_only_exists_where_the_frontend_is_actually_served():
    """프론트를 안 다는 앱(라우터 격리용 소형 app)에는 예외 자체가 없다."""
    from fastapi import FastAPI

    bare = FastAPI()
    assert not is_public_static("GET", "/index.html", bare)
    assert not is_public_static("GET", "/", bare)
    assert getattr(app.state, "serves_frontend", False) is True


def test_backend_owned_segments_are_derived_from_the_router_not_hand_counted():
    segments = backend_owned_segments(app)
    for owned in ("auth", "nodes", "pipeline", "ws", "settings", "run-history", "chat",
                  "workspaces", "draft", "autotrade", "health", "openapi.json", "docs"):
        assert owned in segments, f"{owned} 가 백엔드 소유로 잡히지 않았다"
    # catch-all 폴백은 아무 세그먼트도 소유하지 않는다(그랬다면 예외가 죽는다).
    assert "{spa_path:path}" not in segments


def test_backend_owned_segments_follow_late_registered_routers():
    """캐시가 낡아 새 라우터가 예외로 새지 않는지 — 라우트 수 변화로 자가 치유."""
    from fastapi import FastAPI

    from swing_trader.static_site import register_frontend_routes

    probe = FastAPI()
    register_frontend_routes(probe)
    assert is_public_static("GET", "/late-arrival", probe)

    @probe.get("/late-arrival/thing")
    def _late() -> dict:
        return {}

    assert not is_public_static("GET", "/late-arrival/thing", probe)
    assert not is_public_static("GET", "/late-arrival", probe)


def test_segment_cache_survives_a_one_for_one_route_swap():
    """라우트 **개수는 그대로인데 경로가 바뀐** 경우에도 캐시가 낡지 않는다.

    개수만 세면 이 상황에서 옛 세그먼트 집합이 그대로 쓰이고, 새 라우터가 정적
    예외로 새어 나간다 — "자가 치유"라는 주장의 유일한 빈틈이었다 (이슈 17 N-7).
    """
    from fastapi import FastAPI

    from swing_trader.static_site import register_frontend_routes

    probe = FastAPI()
    register_frontend_routes(probe)

    @probe.get("/first")
    def _first() -> dict:
        return {}

    assert "first" in backend_owned_segments(probe)
    assert not is_public_static("GET", "/first", probe)

    # 1:1 교체 — 개수는 그대로, 경로 공간만 달라진다.
    probe.routes[-1] = probe.routes[-1].__class__(
        "/second", endpoint=_first, methods=["GET"]
    )
    assert "second" in backend_owned_segments(probe)
    assert not is_public_static("GET", "/second", probe)


def test_login_shell_is_reachable_without_a_session(anonymous, frontend_build):
    """리뷰어가 실측한 그 사고 — 로그인 화면 자체를 못 받으면 아무도 못 들어온다."""
    client = anonymous(TestClient(app))
    root = client.get("/")
    assert root.status_code == 200
    assert "swing-trader" in root.text
    assert client.get("/index.html").status_code == 200
    assert client.get("/assets/index-deadbeef.js").status_code == 200
    assert client.get("/favicon.svg").status_code == 200


def test_the_static_exception_does_not_open_any_data_path(anonymous, frontend_build):
    """번들은 열리지만 데이터는 한 곳도 열리지 않는다."""
    client = anonymous(TestClient(app))
    for path in (
        "/nodes",
        "/settings",
        "/auth/users",
        "/auth/me",
        "/run-history",
        "/run-history/abc",
        "/workspaces",
        "/draft",
        "/chat/history",
        "/autotrade/status",
        "/openapi.json",
    ):
        assert client.get(path).status_code == 401, path


def test_static_serving_cannot_escape_the_build_directory(anonymous, frontend_build):
    """정적 서빙이 임의 파일 읽기가 되지 않는다."""
    client = anonymous(TestClient(app))
    secret = frontend_build.parent / "users.json"
    secret.write_text('{"secret": "do-not-serve"}', encoding="utf-8")
    for probe in (
        "/../users.json",
        "/assets/../../users.json",
        "/%2e%2e/users.json",
    ):
        res = client.get(probe)
        assert "do-not-serve" not in res.text, probe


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


# ── 비루프백 노출에서의 same-origin (이슈 17 B-1 회귀) ─────────────────────
#
# 리뷰가 실측한 사고: ``-BindHost 0.0.0.0``으로 열면 **로그인 화면은 정상적으로
# 뜨는데 아이디를 넣는 순간 403 "허용되지 않은 Origin"**이었다. 브라우저는
# same-origin이어도 비-GET·WS에 ``Origin``을 붙이는데(Fetch 표준) 게이트가
# 루프백 목록만 봤기 때문이다. 이 트랙의 존재 이유가 비루프백 접속이라
# **완료 기준 자체가 localhost에서만 참**이었다.
#
# 근본 원인은 테스트에 있었다: ``bad_origin`` 검증이 ``evil.example`` 하나뿐이라
# LAN Origin 시나리오가 어디에도 없었다. 그래서 아래 세 갈래를 모두 고정한다.

LAN_HOST = "192.168.1.50:8000"
LAN_ORIGIN = f"http://{LAN_HOST}"


def test_lan_origin_with_matching_host_can_log_in(anonymous):
    """LAN IP로 접속한 사용자의 로그인이 통과한다 — 설정 없이."""
    from tests.conftest import TEST_OWNER_USERNAME, TEST_PASSWORD

    client = anonymous(TestClient(app))
    res = client.post(
        "/auth/login",
        json={"username": TEST_OWNER_USERNAME, "password": TEST_PASSWORD},
        headers={"origin": LAN_ORIGIN, "host": LAN_HOST},
    )
    assert res.status_code == 200, res.text


def test_lan_origin_with_matching_host_passes_on_every_unsafe_method():
    """게이트를 지나면 그 뒤 라우트가 무엇을 하든 상관없다 — Origin만 본다.

    (``raise_server_exceptions=False``: ``/settings``는 lifespan이 세팅하는 저장소를
    필요로 한다. 여기서 보려는 것은 게이트 판정이므로 그 뒤 실패는 응답으로 받는다.)
    """
    client = TestClient(app, raise_server_exceptions=False)
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        res = client.request(
            method, "/settings", json={}, headers={"origin": LAN_ORIGIN, "host": LAN_HOST}
        )
        assert res.status_code != 403, f"{method} → {res.status_code} {res.text[:200]}"


def test_lan_origin_with_matching_host_can_open_websockets():
    with TestClient(app).websocket_connect(
        "/ws/workspaces?prefix=user", headers={"origin": LAN_ORIGIN, "host": LAN_HOST}
    ) as ws:
        assert ws is not None


def test_same_origin_relaxation_does_not_punch_a_csrf_hole():
    """Origin은 브라우저가 채운다 — 우리 Host와 다르면 여전히 403."""
    client = TestClient(app)
    res = client.post(
        "/settings", json={}, headers={"origin": LAN_ORIGIN, "host": "other.example"}
    )
    assert res.status_code == 403
    assert res.json()["code"] == "bad_origin"

    res = client.post(
        "/settings", json={}, headers={"origin": "https://evil.example", "host": LAN_HOST}
    )
    assert res.status_code == 403
    assert res.json()["code"] == "bad_origin"


def test_same_origin_rejects_a_hostless_or_odd_scheme_origin():
    for origin in ("null", "file://", "javascript:alert(1)", "ftp://192.168.1.50:8000"):
        assert not is_same_origin(origin, LAN_HOST), origin
    assert not is_same_origin(LAN_ORIGIN, None)
    assert not is_same_origin(LAN_ORIGIN, "")


def test_same_origin_normalizes_default_ports_and_case():
    """TLS 종단 프록시 뒤: Origin은 https(443 생략), Host는 호스트명만 온다."""
    assert is_same_origin("https://App.Example.com", "app.example.com")
    assert is_same_origin("https://app.example.com", "app.example.com:443")
    assert is_same_origin("http://app.example.com", "app.example.com:80")
    # 포트가 실제로 다르면 same-origin이 아니다.
    assert not is_same_origin("https://app.example.com:8443", "app.example.com")


def test_explicit_allowlist_still_works_for_genuinely_cross_origin_setups(monkeypatch):
    """프록시가 Host를 자기 값으로 바꿔 넘기는 배포 — 명시 목록이 탈출구다."""
    monkeypatch.setenv("SWING_TRADER_ALLOWED_ORIGINS", "https://app.example.com")
    client = TestClient(app, raise_server_exceptions=False)
    res = client.post(
        "/settings",
        json={},
        headers={"origin": "https://app.example.com", "host": "localhost:8000"},
    )
    assert res.status_code != 403, res.text
    # 목록에 없는 교차 오리진은 그대로 막힌다.
    blocked = client.post(
        "/settings",
        json={},
        headers={"origin": "https://other.example", "host": "localhost:8000"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "bad_origin"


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
        if _is_static_exception(method, template):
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
