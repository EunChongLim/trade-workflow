"""테스트 수집 루트 — `integration` 마커 + **로그인 픽스처** (이슈 13).

## 로그인 픽스처가 게이트를 무력화하지 않는 이유

기존 테스트 1000여 개는 전부 인증 없이 API를 호출한다. 이걸 통과시키는 방법은
두 가지인데, 하나는 함정이다:

  ✗ 게이트를 테스트에서 끄거나 우회 플래그를 둔다 → 게이트가 검증되지 않은 채로
    운영에만 존재하게 된다. 스펙이 명시적으로 금지한 형태.
  ✓ **정상 로그인을 흉내낸다** → 진짜 `AccountService`에 진짜 소유자를 만들고,
    진짜 로그인으로 받은 세션 쿠키를 브라우저처럼 실어 보낸다. 게이트는 매
    요청마다 실제로 돌고, 세션 해석·역할 판정 코드 경로도 그대로 탄다.

여기서 하는 일은 후자다. ``TestClient``에 (a) 세션 쿠키와 (b) ``Origin`` 헤더를
붙이는데, 둘 다 브라우저가 실제로 보내는 것이다(Origin은 CSRF 검사 대상).

"게이트가 실제로 걸려 있다"는 **별도 테스트**가 못 박는다 —
``tests/accounts/test_route_gate.py``. 그 파일은 같은 픽스처 아래에서 쿠키만
비우고 전 라우트가 401인지 검사하므로, 이 픽스처가 우회로 변질되면 곧바로 깨진다.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

# 세션 계정 픽스처의 결과를 모듈 함수(``scoped_app``)에서도 쓸 수 있게 보관한다.
# 픽스처가 autouse라 어떤 테스트 본문이 돌기 전에 반드시 채워져 있다.
_SESSION_ACCOUNTS: dict = {}

# 브라우저가 붙이는 것과 같은 형태 — 게이트의 Origin(CSRF) 검사를 실제로 통과시킨다.
TEST_ORIGIN = "http://localhost:5173"
TEST_OWNER_USERNAME = "testowner"
TEST_MEMBER_USERNAME = "testmember"
TEST_PASSWORD = "test-password-1234"


def pytest_collection_modifyitems(config, items):
    """`integration` 마커 테스트를 일반 `pytest` 호출에서 deselect.

    사용자가 `-m`을 명시한 경우(예: `pytest -m integration` 또는 `-m 'not foo'`)에는
    그 의도를 존중하고 자동 deselect를 적용하지 않는다.
    """
    if config.option.markexpr:
        return

    deselected = []
    remaining = []
    for item in items:
        if item.get_closest_marker("integration"):
            deselected.append(item)
        else:
            remaining.append(item)
    if deselected:
        items[:] = remaining
        config.hook.pytest_deselected(items=deselected)


@pytest.fixture(scope="session")
def auth_accounts(tmp_path_factory):
    """세션 1회: tmp 경로에 진짜 계정 저장소 + 소유자 1 · 멤버 1 + 로그인 토큰.

    세션 스코프인 이유는 scrypt 비용(레코드당 수십 ms) — 테스트마다 해시하면
    게이트 실행 시간이 눈에 띄게 늘어난다. 저장소는 tmp라 실 `.cache/`를 건드리지 않는다.
    """
    from swing_trader.accounts.service import AccountService

    service = AccountService(tmp_path_factory.mktemp("accounts"))
    service.bootstrap_owner(TEST_OWNER_USERNAME, TEST_PASSWORD)
    service.create_member(TEST_MEMBER_USERNAME, TEST_PASSWORD)

    # 쿠키에 실을 토큰은 **로그인 경로로** 받는다 — 토큰을 직접 만들어 넣으면
    # 인증 로직의 절반을 건너뛰게 된다.
    owner_token, owner = service.login(TEST_OWNER_USERNAME, TEST_PASSWORD)
    member_token, member = service.login(TEST_MEMBER_USERNAME, TEST_PASSWORD)
    ns = SimpleNamespace(
        service=service,
        owner=owner,
        member=member,
        owner_token=owner_token,
        member_token=member_token,
    )
    _SESSION_ACCOUNTS["ns"] = ns
    return ns


@pytest.fixture(autouse=True)
def logged_in_as_owner(auth_accounts, monkeypatch, tmp_path):
    """모든 테스트를 "소유자로 로그인한 브라우저" 상태에서 돌린다.

    - **lifespan이 쓸 저장소 뿌리를 tmp로 주입**(루프 3 차단 이슈 A) — `TestClient`
      컨텍스트가 lifespan을 돌리면 설정·원장·KIS 캐시가 조립되는데, 그 뿌리가
      cwd 상대 `.cache/`면 테스트가 **실 데이터에 쓴다**. 앱 코드가 뿌리를
      env로 해석하게 만들고(`deployment.resolve_cache_dir`) 여기서 옮긴다.
    - 앱의 계정 저장소를 tmp 인스턴스로 교체(실 `.cache/users.json` 무접촉)
    - **사용자별 저장소 레지스트리도 tmp 루트로 교체**(이슈 14) — 진짜
      `UserStoreRegistry`를 쓰되 뿌리만 옮긴다. 우회가 아니라 격리다:
      요청→사용자→스토어 해석 경로는 그대로 돌고, 테스트가 실 `.cache/`의
      워크스페이스·실행 이력·AI 대화를 건드리지 않는다.
    - 이후 생성되는 모든 ``TestClient``에 세션 쿠키 + Origin 헤더 부착
    """
    from swing_trader.accounts.sessions import SESSION_COOKIE_NAME
    from swing_trader.deployment import ENV_CACHE_DIR
    from swing_trader.main import app
    from swing_trader.user_data import UserStoreRegistry

    monkeypatch.setenv(ENV_CACHE_DIR, str(tmp_path / "cache"))
    monkeypatch.setattr(app.state, "accounts", auth_accounts.service, raising=False)
    monkeypatch.setattr(
        app.state,
        "user_stores",
        UserStoreRegistry(tmp_path / "cache", scratch_root=tmp_path / "scratch"),
        raising=False,
    )

    # 어떤 테스트가 로그아웃/무효화로 공용 세션을 죽였다면 **실제 로그인으로**
    # 다시 받는다 — 토큰을 직접 만들어 넣지 않는다(그러면 우회가 된다).
    if auth_accounts.service.resolve(auth_accounts.owner_token) is None:
        auth_accounts.owner_token, _ = auth_accounts.service.login(
            TEST_OWNER_USERNAME, TEST_PASSWORD
        )
    if auth_accounts.service.resolve(auth_accounts.member_token) is None:
        auth_accounts.member_token, _ = auth_accounts.service.login(
            TEST_MEMBER_USERNAME, TEST_PASSWORD
        )

    original_init = TestClient.__init__

    def _init_logged_in(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.headers["origin"] = TEST_ORIGIN
        self.cookies.set(SESSION_COOKIE_NAME, auth_accounts.owner_token)

    monkeypatch.setattr(TestClient, "__init__", _init_logged_in)
    yield auth_accounts


@pytest.fixture
def stores(logged_in_as_owner):
    """소유자의 `UserStores` — 테스트가 스토어를 갈아 끼울 때의 단일 창구 (이슈 14).

    이슈 14 전에는 `client.app.state.run_history = ...` 처럼 앱 전역을 덮었다.
    이제 그 자리는 **사용자별**이므로 여기서 꺼낸다 — 라우트가 보는 것과
    정확히 같은 인스턴스라, 갈아 끼운 것이 실제로 쓰이는지도 이 경로가 보증한다.
    """
    from swing_trader.main import app

    return app.state.user_stores.for_user(logged_in_as_owner.owner.id, is_owner=True)


@pytest.fixture
def member_stores(logged_in_as_owner):
    """멤버(비소유자)의 `UserStores` — 교차 조회가 막히는지 검증할 때 쓴다."""
    from swing_trader.main import app

    return app.state.user_stores.for_user(logged_in_as_owner.member.id)


def scoped_app(*routers, root):
    """라우터만 격리 검증하는 작은 app — **진짜 게이트 + 진짜 사용자 저장소** 포함.

    이슈 14 전에는 이런 fake app이 ``app.state.workspaces = ...`` 한 줄이면 됐다.
    이제 라우트가 "요청 → 사용자 → 그 사용자의 저장소"를 거치므로 그 층 없이는
    라우터를 켤 수 없다 — 그래서 여기서 게이트와 레지스트리를 **진짜로** 단다.
    autouse ``logged_in_as_owner``가 TestClient에 소유자 쿠키를 붙이므로 호출은
    그대로 통과하고, 쿠키를 비우면(``anonymous``) 401이 난다. 우회가 아니다.

    픽스처가 아니라 함수인 이유: 기존 fake-app 테스트 수십 개가 ``_app(tmp_path)``
    형태로 호출한다. 세션 계정은 autouse 픽스처가 이미 만들어 둔 것을 재사용한다.

    반환: ``(app, owner_stores)``.
    """
    from fastapi import FastAPI

    from swing_trader.accounts.gate import AuthGateMiddleware
    from swing_trader.user_data import UserStoreRegistry

    ns = _SESSION_ACCOUNTS["ns"]
    app = FastAPI()
    for r in routers:
        app.include_router(r)
    app.add_middleware(AuthGateMiddleware)
    app.state.accounts = ns.service
    root = Path(root)
    app.state.user_stores = UserStoreRegistry(
        root / "cache", scratch_root=root / "scratch"
    )
    return app, app.state.user_stores.for_user(ns.owner.id, is_owner=True)


@pytest.fixture
def frontend_build(tmp_path, monkeypatch):
    """가짜 프론트 빌드 산출물 (이슈 17 A항).

    실제 ``frontend/dist``가 있느냐 없느냐에 따라 테스트 결과가 달라지면 안 된다
    (개발자 머신엔 있고 CI엔 없다). ``SWING_TRADER_FRONTEND_DIST``로 tmp 디렉토리를
    가리켜 **항상 같은 산출물**을 보게 만든다. 반환값의 부모 디렉토리는 빌드 밖이라
    경로 탈출 검증에 쓴다.
    """
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><html lang="ko"><head><title>swing-trader</title></head>'
        '<body><div id="root"></div></body></html>',
        encoding="utf-8",
    )
    (dist / "assets" / "index-deadbeef.js").write_text("export const x = 1;\n", encoding="utf-8")
    (dist / "assets" / "index-deadbeef.css").write_text(":root{}\n", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    monkeypatch.setenv("SWING_TRADER_FRONTEND_DIST", str(dist))
    return dist


@pytest.fixture
def as_member(auth_accounts):
    """비소유자(member) 클라이언트 팩토리 — 소유자 전용 경로 검증용."""
    from swing_trader.accounts.sessions import SESSION_COOKIE_NAME

    def _apply(client: TestClient) -> TestClient:
        client.cookies.set(SESSION_COOKIE_NAME, auth_accounts.member_token)
        return client

    return _apply


@pytest.fixture
def anonymous():
    """미인증 클라이언트 팩토리 — 쿠키만 비운다(Origin은 브라우저처럼 유지)."""

    def _apply(client: TestClient) -> TestClient:
        client.cookies.clear()
        return client

    return _apply


@pytest.fixture(autouse=True)
def _reset_auth_failure_memo():
    """프로세스 전역 인증 실패 기억을 테스트 간에 비운다.

    ``AUTH_FAILURE_MEMO``는 자격과 같은 수명(프로세스 1벌)이라 의도적으로
    전역이다 — 테스트 순서에 따라 새 나가지 않게 여기서 못 박는다.
    """
    from swing_trader.chat.auth import AUTH_FAILURE_MEMO

    AUTH_FAILURE_MEMO.clear()
    yield
    AUTH_FAILURE_MEMO.clear()
