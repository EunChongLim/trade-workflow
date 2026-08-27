"""전 경로 인증 게이트 (이슈 13 D항).

**왜 미들웨어인가**: 라우터마다 ``dependencies=[Depends(...)]``를 붙이는 방식은
"다음에 라우터가 하나 늘면 뚫린다". 여기선 순수 ASGI 미들웨어 하나가 **거부를
기본값**으로 삼고, 통과시킬 경로만 아래 화이트리스트에 명시한다. 새 라우트는
등록되는 즉시 자동으로 잠긴다 — 손으로 셀 목록이 없다.

HTTP와 WebSocket을 **같은 자리에서** 판정한다는 점도 미들웨어를 고른 이유다.
``BaseHTTPMiddleware``는 WS를 보지 못하고, FastAPI 의존성은 라우터별로 흩어진다.
``/ws/pipeline/run`` · ``/ws/chat`` · ``/ws/workspaces``가 전부 같은 규칙을 받는다.

**감사(multiuser-audit.md §1.4)의 구멍 3개가 여기서 함께 닫힌다**:
  - ``POST /chat/claude-auth/open-login`` — 서버 데스크톱에 콘솔 창을 띄우는
    동작이라 인증 + **소유자 전용**(아래 OWNER_ONLY_ROUTES).
  - ``GET /run-history/{run_id}`` — 인증 필요(사용자별 격리 자체는 이슈 14).
  - 워크스페이스 broker WS — 인증 필요(구독 필터 사용자화는 이슈 14).
"""

from __future__ import annotations

import os
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .sessions import SESSION_COOKIE_NAME

# 요청 scope에 심는 키 — 라우트가 ``dependencies.get_current_user``로 꺼낸다.
SCOPE_USER_KEY = "swing_trader_user"
SCOPE_TOKEN_KEY = "swing_trader_session_token"

# WS 표기 — (method, path) 튜플에서 HTTP 메서드 자리에 쓴다.
WS_METHOD = "WEBSOCKET"

# 인증 없이 도달 가능한 유일한 경로들. 스펙: "예외는 로그인·부트스트랩·헬스체크뿐".
#   - /health          기동 확인(데이터 없음)
#   - /auth/state      로그인 화면이 "부트스트랩인가 로그인인가"를 알아야 그려진다
#   - /auth/bootstrap  최초 소유자 생성(소유자가 이미 있으면 라우터가 409)
#   - /auth/login      로그인 그 자체
# 이 집합은 tests/accounts/test_route_gate.py가 **정확히 이 값인지** 단언한다 —
# 화이트리스트가 조용히 늘어나는 것을 막기 위해서다.
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        # HEAD로 찌르는 헬스체크 도구(로드밸런서·감시 스크립트)가 401을 받지
        # 않도록 같이 공개한다.
        # ⚠️ FastAPI의 ``APIRoute``는 Starlette의 ``Route``와 달리 **GET에 HEAD를
        # 자동 추가하지 않는다**(``/openapi.json`` 같은 Starlette 기본 라우트만
        # 자동으로 붙는다). 그래서 ``/health``는 ``api_route(methods=["GET","HEAD"])``로
        # 직접 등록한다 — 게이트만 열어 두고 라우트가 없으면 405가 나서
        # 헬스체크 도구 입장에서는 여전히 실패다 (이슈 17 리뷰 N-2).
        ("HEAD", "/health"),
        ("GET", "/auth/state"),
        ("POST", "/auth/bootstrap"),
        ("POST", "/auth/login"),
    }
)

# ── 정적 프론트 공개 예외 (이슈 17 A항) ────────────────────────────────────
#
# **왜 뚫어야 하는가**: 프로덕션 모드에서는 백엔드가 프론트 빌드까지 서빙한다.
# 게이트가 여기까지 401을 걸면 **로그인 화면 자체를 받을 수 없어 아무도 못
# 들어온다** — 리뷰어가 실측한 그대로다.
#
# **왜 데이터 유출이 아닌가**: 여기서 열리는 것은 `frontend/dist`의 빌드 산출물
# (index.html + 컨텐츠 해시가 박힌 JS/CSS 번들 + 아이콘)뿐이다. 세 가지가 근거다.
#   1. **사용자 무관** — 모든 방문자에게 같은 바이트다. 사용자별 데이터는 전부
#      REST/WS로만 오고, 그 경로는 한 곳도 열리지 않는다(아래 세그먼트 제외).
#   2. **로그인 화면과 같은 것** — 어차피 익명 방문자가 받아야 그릴 수 있는
#      자산이다. 공개 로그인 페이지를 서빙하는 것과 같은 노출 수준이다.
#   3. **안전 메서드 전용** — GET/HEAD만. 상태를 바꾸는 요청은 예외가 없다.
#
# **왜 조용히 넓어지지 않는가**: 이 예외의 경계가 손으로 센 목록이 아니다.
# 백엔드가 소유한 첫 경로 세그먼트를 **런타임에 ``app.routes``에서 뽑아** 제외한다
# (``backend_owned_segments``). 새 라우터를 include 하는 순간 그 세그먼트는
# 자동으로 예외 밖이 된다 — 게이트의 "거부가 기본값" 설계가 그대로 유지된다.
# tests/accounts/test_route_gate.py가 등록된 전 라우트에 대해 이걸 단언한다.
#
# ⚠️ **한 가지 빈틈이 있고, 코드가 아니라 테스트가 막는다**: 첫 세그먼트 자체가
# 경로 파라미터인 라우트(``/{tenant}/report``)는 아무 세그먼트도 소유하지 않아
# 이 예외에 걸린다. 미들웨어는 라우팅 이전에 돌기 때문에 경로 템플릿을 매칭할
# 수 없어 런타임에 구분할 방법이 없다. 대신
# ``test_static_exception_never_covers_a_registered_backend_route``가 전 라우트를
# 순회하며 그 형태를 **등록되는 즉시 실패시킨다** — 그런 라우트가 필요해지면
# 테스트가 먼저 깨지고, 그때 설계를 다시 본다.

# 안전 메서드만 — 정적 자산에 POST/PUT/DELETE가 있을 이유가 없다.
PUBLIC_STATIC_METHODS = frozenset({"GET", "HEAD"})

# 경로 세그먼트가 아니라 라우트 템플릿의 파라미터(``{run_id}``)인지 판정.
_PATH_PARAM = "{"


def first_segment(path: str) -> str:
    """``/assets/index-a1b2.js`` → ``assets``. 루트(``/``)는 빈 문자열."""
    return path.lstrip("/").split("/", 1)[0]


def collect_route_segments(routes) -> set[str]:
    """등록된 라우트들이 소유한 **첫 경로 세그먼트** 집합.

    ``Mount``(서브앱·StaticFiles) 아래까지 내려간다. 첫 세그먼트가 경로 파라미터인
    라우트(정적 폴백의 catch-all이 바로 그것)는 아무것도 소유하지 않는다.
    """
    owned: set[str] = set()
    for route in routes:
        path = getattr(route, "path", "")
        segment = first_segment(path)
        if segment and not segment.startswith(_PATH_PARAM):
            owned.add(segment)
        child = getattr(route, "routes", None)
        if child:
            owned |= collect_route_segments(child)
    return owned


def route_fingerprint(routes) -> tuple[str, ...]:
    """캐시 무효화 키 — 최상위 라우트 경로들의 정렬 튜플.

    개수만 세면 라우트가 **1:1로 교체**될 때 캐시가 낡는다(개수는 그대로인데
    경로 공간이 달라진 상태). 그 상태의 낡은 캐시는 곧 정적 예외가 새 라우트를
    삼키는 구멍이므로, "자가 치유"를 주장하려면 경로 자체를 키로 써야 한다.
    """
    return tuple(sorted(getattr(route, "path", "") for route in routes))


def backend_owned_segments(app) -> frozenset[str]:
    """``collect_route_segments``의 앱별 캐시.

    라우트 경로 집합이 달라지면 다시 계산한다 — 늦게 include 되거나 교체된
    라우터가 예외 밖으로 빠지지 않게 하는 자가 치유 장치다(캐시가 조용히 낡으면
    그게 곧 구멍이다).
    """
    state = getattr(app, "state", None)
    if state is None:  # pragma: no cover - 방어
        return frozenset(collect_route_segments(getattr(app, "routes", [])))
    routes = getattr(app, "routes", [])
    fingerprint = route_fingerprint(routes)
    cached = getattr(state, "route_segment_cache", None)
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    segments = frozenset(collect_route_segments(routes))
    state.route_segment_cache = (fingerprint, segments)
    return segments


def is_public_static(method: str, path: str, app) -> bool:
    """이 요청이 "인증 없이 받아야 하는 프론트 자산"인가.

    프론트를 실제로 서빙하도록 배선된 앱(``register_frontend_routes``)에서만
    참이 된다. 라우터 격리용 소형 app이나 테스트 app에는 예외 자체가 없다.
    """
    if method not in PUBLIC_STATIC_METHODS:
        return False
    if not getattr(getattr(app, "state", None), "serves_frontend", False):
        return False
    return first_segment(path) not in backend_owned_segments(app)


# 로그인만으로는 부족하고 role=owner여야 하는 경로.
OWNER_ONLY_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        # 서버 머신에 콘솔 창을 띄운다(subprocess, shell=True) — 소유자의 데스크톱.
        ("POST", "/chat/claude-auth/open-login"),
        # oauth_token.json을 덮어쓰고 os.environ["CLAUDE_CODE_OAUTH_TOKEN"]을
        # **프로세스 전역**으로 바꾼다(clear는 pop). 즉 멤버 한 명이 소유자의
        # Claude 장기 토큰을 갈아치우거나 지워 전원의 AI 패널을 죽일 수 있다 —
        # 창 하나 띄우는 open-login보다 파급이 크다.
        ("POST", "/chat/claude-auth/token"),
        ("DELETE", "/chat/claude-auth/token"),
        # 사용자 관리
        ("GET", "/auth/users"),
        ("POST", "/auth/users"),
        # 자동매매 알림 [테스트 전송] — 소유자의 텔레그램 채널로 **실제 메시지**를
        # 쏜다. 거래 평면 설정(이슈 15 D항)이라 소유자 전용이고, `/settings`는
        # 멤버도 쓰는 라우터라 서브트리가 아닌 이 한 경로만 잠근다.
        ("POST", "/settings/autotrade-notify/test"),
        # 런타임 API 키(비밀) — os.environ은 프로세스 전역이라 멤버 변경이
        # 전원의 실행에 영향. 읽기(마스킹 목록)도 소유자만.
        ("GET", "/settings/env-keys"),
        ("PUT", "/settings/env-keys"),
    }
)
# path 파라미터가 있는 소유자 전용 경로는 접두사로 판정(경로 템플릿 매칭 불가 —
# 미들웨어는 라우팅 이전에 돈다).
OWNER_ONLY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("DELETE", "/auth/users/"),
    ("PATCH", "/auth/users/"),
    ("DELETE", "/settings/env-keys/"),
)

# **메서드 무관** 소유자 전용 서브트리 — 거래 평면 전체 (이슈 15 A항, PRD "거래
# 평면 = 소유자 전용"). 위의 (메서드, 경로) 목록과 달리 메서드를 적지 않는 이유가
# 곧 이 상수의 존재 이유다: ``/autotrade/*``에 라우트가 하나 늘거나 기존 라우트에
# 메서드가 붙어도 **자동으로** 잠겨야 한다. 손으로 세는 목록은 다음에 뚫린다.
#
# 게이트는 이 이슈의 **바깥쪽 겹**일 뿐이다. 안쪽 겹은 라우터 레벨
# ``dependencies=[Depends(require_owner)]``(api/autotrade.py) — 경로 접두사가
# 바뀌면 여기 규칙은 빗나가지만 그쪽은 따라온다.
# ``/cockpit``도 같은 평면이다 — 소유자의 모의계좌 잔고·보유·주문을 그대로
# 비추는 창이라, 읽기 전용이라는 이유로 멤버에게 열면 거래 평면이 새어 나간다.
# ``/node-builds``·``/system``(ADR 0015)도 같은 급이다 — 빌드는 저장소 master에
# 코드를 머지하고 재시작은 프로세스를 갈아치운다. 안쪽 겹은 api/node_builds.py의
# 라우터 레벨 require_owner.
OWNER_ONLY_PATH_PREFIXES: tuple[str, ...] = (
    "/autotrade",
    "/cockpit",
    "/node-builds",
    "/system",
)

# 상태를 바꾸는 HTTP 메서드 — CSRF 검사 대상.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# 루프백 호스트는 같은 신뢰 경계로 본다. run.ps1의 ``-FrontendPort``로 포트가
# 바뀌어도 동작해야 하고, 이 앱은 기본 바인드가 127.0.0.1이다(외부 노출은 이슈 17).
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})


def extra_allowed_origins() -> frozenset[str]:
    raw = os.environ.get("SWING_TRADER_ALLOWED_ORIGINS", "")
    return frozenset(o.strip() for o in raw.split(",") if o.strip())


# 스킴별 기본 포트 — Origin은 기본 포트를 생략하지만 Host 헤더는 붙여 보낼 수
# 있다. 둘을 문자열로 대조하려면 같은 형태로 정규화해야 한다.
_DEFAULT_PORTS = {"http": ":80", "https": ":443"}


def _authority(value: str, scheme: str) -> str:
    """``host:port``를 소문자로 정규화(스킴 기본 포트는 제거)."""
    authority = (value or "").strip().lower()
    default = _DEFAULT_PORTS.get(scheme)
    if default and authority.endswith(default):
        authority = authority[: -len(default)]
    return authority


def is_same_origin(origin: str, host_header: str | None) -> bool:
    """요청이 **자기 자신**에서 왔는가 (Origin의 host:port == Host 헤더).

    이 판정이 왜 필요한가: 브라우저는 same-origin이어도 비-GET 요청과 WS
    핸드셰이크에 ``Origin``을 붙인다(Fetch 표준). 그래서 루프백 목록만 보던
    시절에는 ``http://192.168.1.50:8000``으로 접속한 사용자의 **로그인 POST가
    자기 자신의 Origin 때문에 403**이었다 — 로그인 화면은 멀쩡히 그려지고
    아이디를 넣는 순간에만 "허용되지 않은 Origin"이 뜨는, 최악의 실패 모양이다.
    비루프백 노출이 이 트랙의 존재 이유이므로 **설정 없이** 동작해야 한다.

    이 완화가 CSRF를 뚫지 않는 이유: ``Origin``은 브라우저가 **공격자 페이지의
    출처로** 채우고 스크립트가 위조할 수 없다. 그 값이 우리 ``Host``와 같아지려면
    공격자 페이지가 우리 오리진에서 서빙돼야 하는데, 그건 이미 same-origin이다.
    (``Host``는 클라이언트가 조작할 수 있지만, 조작해 봐야 **자기 Origin과 맞추는
    것**뿐이라 남의 쿠키를 태우는 CSRF의 전제가 성립하지 않는다.)

    스킴은 비교하지 않는다 — TLS를 종단하는 리버스 프록시 뒤에서는 Origin이
    ``https://``인데 백엔드가 받는 요청은 평문이라 스킴이 구조적으로 어긋난다.
    host:port가 같다는 것으로 same-origin 판정에는 충분하다.

    ⚠️ 리버스 프록시가 ``Host``를 자기 값으로 바꿔 넘기면(``proxy_set_header
    Host localhost:8000``) 이 판정은 성립하지 않는다. 그때는 원래 호스트를
    보존하도록 프록시를 고치거나 ``SWING_TRADER_ALLOWED_ORIGINS``에 명시한다.
    """
    if not host_header:
        return False
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https"):
        return False
    return _authority(parts.netloc, parts.scheme) == _authority(host_header, parts.scheme)


def is_allowed_origin(origin: str, host_header: str | None = None) -> bool:
    """CSRF 판정용 Origin 허용 규칙.

    세 가지만 통과한다:
      1. ``SWING_TRADER_ALLOWED_ORIGINS``에 명시된 출처(교차 오리진 배포용)
      2. **자기 자신**(``is_same_origin``) — 바인드 주소가 무엇이든 설정 없이 동작
      3. 루프백(localhost/127.0.0.1) — 포트 무관. 개발 모드는 프론트(:5173)와
         백엔드(:8000)가 **다른 포트**라 same-origin이 아니고, 같은 머신의 다른
         포트는 이미 같은 신뢰 경계다.
    """
    if origin in extra_allowed_origins():
        return True
    if is_same_origin(origin, host_header):
        return True
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https"):
        return False
    return (parts.hostname or "") in _LOOPBACK_HOSTS


def route_path(scope: Scope) -> str:
    """``scope["path"]``에서 ``root_path`` 접두사를 뗀 **라우팅 경로**.

    ASGI의 ``scope["path"]``는 root_path를 포함한다(리버스 프록시 뒤 서브패스
    배포). 원문 문자열로 화이트리스트를 대조하면 ``/app/auth/users``가
    ``/auth/users``에 매칭되지 않아 **소유자 전용 판정이 조용히 빠진다** —
    인증은 fail-closed인데 인가만 fail-open이 되는 최악의 비대칭이다.
    라우터가 보는 경로와 같은 값을 여기서도 본다.
    """
    path = scope.get("path", "")
    root = scope.get("root_path", "") or ""
    if root and path.startswith(root):
        stripped = path[len(root):]
        return stripped if stripped.startswith("/") else "/" + stripped
    return path


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}


def session_token_from_cookie(cookie_header: str | None) -> str | None:
    if not cookie_header:
        return None
    jar = SimpleCookie()
    try:
        jar.load(cookie_header)
    except Exception:
        return None
    morsel = jar.get(SESSION_COOKIE_NAME)
    return morsel.value if morsel else None


class _Denied(Exception):
    def __init__(self, status: int, code: str, detail: str, ws_code: int = 1008) -> None:
        self.status = status
        self.code = code
        self.detail = detail
        self.ws_code = ws_code


class AuthGateMiddleware:
    """거부가 기본값인 순수 ASGI 게이트. HTTP·WebSocket 공통."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        try:
            self._authorize(scope)
        except _Denied as denied:
            await self._reject(scope, receive, send, denied)
            return
        await self.app(scope, receive, send)

    # ── 판정 ──

    def _authorize(self, scope: Scope) -> None:
        is_ws = scope["type"] == "websocket"
        method = WS_METHOD if is_ws else scope["method"].upper()
        path = route_path(scope)
        headers = _headers(scope)

        # CORS preflight는 자격도 본문도 없다 — 통과시키지 않으면 브라우저가
        # 교차 출처 요청 자체를 못 보낸다.
        if method == "OPTIONS":
            return

        self._check_origin(method, is_ws, headers)

        if (method, path) in PUBLIC_ROUTES:
            return

        # 프론트 번들 — 로그인 화면을 그리려면 익명으로 받아야 한다 (이슈 17 A항).
        # 근거와 경계는 위 PUBLIC_STATIC_* 주석 참조.
        if is_public_static(method, path, scope.get("app")):
            return

        accounts = getattr(getattr(scope.get("app"), "state", None), "accounts", None)
        if accounts is None:
            raise _Denied(
                503, "accounts_unavailable", "계정 저장소가 배선되지 않았습니다.", 1013
            )

        token = session_token_from_cookie(headers.get("cookie"))
        user = accounts.resolve(token)
        if user is None:
            raise _Denied(401, "unauthenticated", "로그인이 필요합니다.")

        if self._is_owner_only(method, path) and user.role != "owner":
            raise _Denied(
                403,
                "owner_only",
                "소유자 계정만 사용할 수 있는 기능입니다.",
            )

        scope[SCOPE_USER_KEY] = user
        scope[SCOPE_TOKEN_KEY] = token

    def _check_origin(self, method: str, is_ws: bool, headers: dict[str, str]) -> None:
        """CSRF 방어 — Origin 검증. 쿠키의 ``SameSite=Lax``와 **부분적으로** 이중.

        WS 핸드셰이크와 상태 변경 메서드가 대상이다. WS를 포함하는 게 핵심인데,
        ``SameSite``는 WebSocket 핸드셰이크의 쿠키를 막아 주지 않기 때문이다.

        ⚠️ "이중"이 성립하지 않는 구간이 하나 있다. ``SameSite``는 *site* 단위이고
        **포트는 site에 포함되지 않는다** — ``http://localhost:9999`` → ``:8000``은
        same-site라 Lax가 아무것도 막지 않는다. 그런데 그 자리가 바로 아래
        ``is_allowed_origin``이 루프백을 포트 무관으로 허용하는 구간이라, 두 방어가
        **동시에 꺼진다**. 즉 같은 머신에서 임의 포트로 뜬 페이지는 CSRF를 걸 수
        있다. 이 앱은 기본 바인드가 127.0.0.1이라 "같은 머신"이 이미 신뢰 경계
        안이라고 보고 받아들인 트레이드오프다(외부 노출은 이슈 17).

        비루프백으로 노출할 때는 ``is_same_origin``(Origin의 host:port == Host)이
        이 검사를 통과시킨다 — 그 경로에서도 위 이중 방어의 성질은 같다.

        Origin이 **없으면** 통과시킨다: 브라우저는 교차 출처 POST/PUT/DELETE와
        WS 핸드셰이크에 Origin을 항상 붙인다. 즉 Origin 없는 요청은 브라우저가
        만든 게 아니고, 브라우저 밖에는 피해자의 쿠키를 자동으로 실어 보낼
        경로(ambient authority)가 없다 — CSRF의 전제 자체가 성립하지 않는다.
        """
        if not is_ws and method not in UNSAFE_METHODS:
            return
        origin = headers.get("origin")
        if origin is None:
            return
        # Host를 함께 넘긴다 — same-origin이면 바인드 주소가 무엇이든 통과한다
        # (LAN/도메인 노출에서 로그인 자체가 막히던 사고. is_same_origin 참조).
        if not is_allowed_origin(origin, headers.get("host")):
            raise _Denied(
                403,
                "bad_origin",
                f"허용되지 않은 Origin입니다: {origin}",
            )

    @staticmethod
    def _is_owner_only(method: str, path: str) -> bool:
        if (method, path) in OWNER_ONLY_ROUTES:
            return True
        if any(
            method == m and path.startswith(prefix)
            for m, prefix in OWNER_ONLY_PREFIXES
        ):
            return True
        # 서브트리 전체 — ``/autotrade`` 자기 자신과 그 아래만. ``startswith``를
        # 그냥 쓰면 ``/autotrade-public`` 같은 **다른** 경로까지 삼킨다(반대로
        # 과잉 차단). 경계를 ``/``로 못 박는다.
        return any(
            path == prefix or path.startswith(prefix + "/")
            for prefix in OWNER_ONLY_PATH_PREFIXES
        )

    # ── 거부 응답 ──

    async def _reject(
        self, scope: Scope, receive: Receive, send: Send, denied: _Denied
    ) -> None:
        if scope["type"] == "websocket":
            # ASGI: websocket.connect를 받고 accept 없이 close하면 핸드셰이크 거부.
            message = await receive()
            if message["type"] != "websocket.connect":  # pragma: no cover - 방어
                return
            await send(
                {
                    "type": "websocket.close",
                    "code": denied.ws_code,
                    "reason": denied.code,
                }
            )
            return
        response = JSONResponse(
            status_code=denied.status,
            content={"detail": denied.detail, "code": denied.code},
        )
        await response(scope, receive, send)
