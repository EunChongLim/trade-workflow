"""프로덕션 단일 오리진 — 프론트 빌드 서빙 + ``/api`` 재작성 (이슈 17 A항).

게이트 예외 쪽 검증은 tests/accounts/test_route_gate.py에 있다(화이트리스트가
넓어지는 자리라 전수 테스트 옆에 붙여 두는 편이 안전하다). 여기서는 **서빙 자체**가
두 모드에서 옳게 도는지를 본다.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from swing_trader.main import app
from swing_trader.static_site import (
    API_PREFIX,
    BUILD_MISSING_DETAIL,
    DEFAULT_DIST,
    frontend_dist,
    resolve_within,
)


# ── 빌드 위치 ──


def test_default_dist_is_package_relative_not_cwd_relative():
    """백엔드를 어느 디렉토리에서 띄우든 화면이 사라지면 안 된다.

    (``.cache/``는 반대로 cwd 상대다 — 그 규약을 여기까지 끌고 오면
    ``backend/`` 밖에서 띄웠을 때 프론트가 통째로 404가 된다.)
    """
    assert DEFAULT_DIST.is_absolute()
    assert DEFAULT_DIST.name == "dist"
    assert DEFAULT_DIST.parent.name == "frontend"


def test_dist_can_be_overridden(frontend_build):
    assert frontend_dist() == frontend_build


# ── 경로 탈출 ──


def test_resolve_within_serves_only_files_inside_the_build(frontend_build):
    assert resolve_within(frontend_build, "index.html") is not None
    assert resolve_within(frontend_build, "assets/index-deadbeef.js") is not None
    assert resolve_within(frontend_build, "") is None
    assert resolve_within(frontend_build, "assets") is None  # 디렉토리
    assert resolve_within(frontend_build, "nope.js") is None
    assert resolve_within(frontend_build, "../users.json") is None
    assert resolve_within(frontend_build, "assets/../../users.json") is None
    assert resolve_within(frontend_build, "/etc/passwd") is None
    assert resolve_within(frontend_build, "..\\users.json") is None


# ── 서빙 ──


def test_index_is_served_at_root(frontend_build):
    res = TestClient(app).get("/")
    assert res.status_code == 200
    assert "swing-trader" in res.text
    assert res.headers["cache-control"] == "no-cache"


def test_hashed_assets_are_served_and_cached_forever(frontend_build):
    res = TestClient(app).get("/assets/index-deadbeef.js")
    assert res.status_code == 200
    assert "immutable" in res.headers["cache-control"]


def test_unknown_paths_fall_back_to_the_spa_shell(frontend_build):
    res = TestClient(app).get("/some/deep/link")
    assert res.status_code == 200
    assert "<div id=\"root\">" in res.text


def test_real_backend_routes_are_never_intercepted(frontend_build):
    """폴백이 등록된 라우트를 삼키지 않는다 — 로그인한 사용자 기준."""
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/nodes").status_code == 200
    assert isinstance(client.get("/openapi.json").json(), dict)


def test_missing_build_gives_a_readable_instruction(monkeypatch, tmp_path):
    """개발 모드로 띄운 백엔드에 직접 접속했을 때 빈 화면 대신 안내를 준다."""
    monkeypatch.setenv("SWING_TRADER_FRONTEND_DIST", str(tmp_path / "no-such-dist"))
    res = TestClient(app).get("/")
    assert res.status_code == 404
    payload = res.json()
    assert payload["code"] == "frontend_not_built"
    assert payload["detail"] == BUILD_MISSING_DETAIL
    assert "build" in payload["detail"]


# ── ``/api`` 재작성 — Vite 프록시와 같은 규칙 ──


def test_api_prefix_reaches_the_same_routes(frontend_build):
    """프론트의 상대 경로 전제가 프로덕션(프록시 없음)에서도 성립한다."""
    client = TestClient(app)
    assert client.get(API_PREFIX + "/nodes").status_code == 200
    assert client.get(API_PREFIX + "/health").json() == {"status": "ok"}
    assert client.get(API_PREFIX + "/auth/me").json()["role"] == "owner"


def test_missing_api_paths_answer_in_json_not_html(frontend_build):
    """오타난 엔드포인트가 200 HTML로 돌아오면 원인이 "서버가 이상하다"로 보인다.

    프론트의 ``readError``는 응답을 JSON으로 읽는다. SPA 셸을 받으면 파싱 에러가
    나면서 진짜 원인(경로 오타)이 지워진다 (이슈 17 리뷰 N-1).
    """
    client = TestClient(app)
    for path in ("/api/does-not-exist", "/api/nodes/typo", "/api/api/health"):
        res = client.get(path)
        assert res.status_code == 404, f"{path} → {res.status_code}"
        assert res.json()["code"] == "not_found", path
        assert "text/html" not in res.headers["content-type"]


def test_the_spa_shell_still_wins_for_non_api_paths(frontend_build):
    """404 JSON 규칙이 화면 폴백까지 삼키면 안 된다."""
    res = TestClient(app).get("/some/deep/link")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]


def test_head_works_for_the_shell_and_assets(frontend_build):
    """헬스체크·프리페치 도구가 HEAD로 찔러도 405가 아니다 (이슈 17 리뷰 N-2)."""
    client = TestClient(app)
    assert client.head("/").status_code == 200
    assert client.head("/assets/index-deadbeef.js").status_code == 200
    assert client.head("/health").status_code == 200


def test_api_prefix_preserves_root_path():
    """리버스 프록시 서브패스 배포 — ``/app/api/nodes`` → ``/app/nodes``."""
    client = TestClient(app, root_path="/app")
    assert client.get("/app/api/nodes").status_code == 200


def test_bare_api_prefix_is_not_a_route(frontend_build):
    """``/api`` 단독은 어느 라우트도 아니다 — SPA 셸이 아니라 404 JSON."""
    res = TestClient(app).get(API_PREFIX)
    assert res.status_code == 404
    assert res.json()["code"] == "not_found"


def test_websocket_paths_are_untouched_by_the_rewrite():
    """``/ws``는 Vite 프록시도 재작성하지 않는다 — 프로덕션도 그대로여야 한다.

    (재작성이 ``/ws``까지 건드리면 프로덕션에서 실행·AI·워크스페이스 WS가 통째로
    죽는다. 개발 모드에서는 프록시가 가려 주므로 여기서 못 박아 둔다.)
    """
    with TestClient(app).websocket_connect("/ws/workspaces?prefix=user") as ws:
        assert ws is not None
