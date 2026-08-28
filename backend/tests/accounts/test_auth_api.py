"""인증 API — 부트스트랩 / 로그인 / 로그아웃 / 사용자 관리 (이슈 13 B·C항).

부트스트랩 계열은 "소유자가 아직 없는 앱"을 필요로 하므로, 이 파일 안에서
``app.state.accounts``를 **빈** 저장소로 갈아 끼운다(루트 conftest가 넣어 준
공용 저장소 대신). 게이트·미들웨어는 그대로 살아 있다.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from swing_trader.accounts.sessions import SESSION_COOKIE_NAME
from swing_trader.accounts.service import AccountService
from swing_trader.main import app

PW = "bootstrap-pass-1234"


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """소유자 계정이 아직 없는 앱 + 미인증(쿠키 없는) 클라이언트."""
    monkeypatch.setattr(app.state, "accounts", AccountService(tmp_path / "acc"))
    client = TestClient(app)
    client.cookies.clear()
    return client


# ── B. 첫 기동 부트스트랩 ──


def test_locked_app_reports_bootstrap_required(fresh):
    state = fresh.get("/auth/state").json()
    assert state == {
        "bootstrap_required": True,
        "authenticated": False,
        "user": None,
        "locked_reason": None,
    }


def test_data_routes_are_locked_before_bootstrap(fresh):
    assert fresh.get("/nodes").status_code == 401


def test_bootstrap_creates_owner_and_logs_in(fresh):
    res = fresh.post("/auth/bootstrap", json={"username": "Eunchong", "password": PW})
    assert res.status_code == 201
    body = res.json()
    assert body["id"] == "eunchong"
    assert body["username"] == "Eunchong"
    assert body["role"] == "owner"
    # 이제 데이터 라우트에 도달한다 (쿠키는 응답의 Set-Cookie로 자동 저장)
    assert fresh.get("/nodes").status_code == 200
    assert fresh.get("/auth/state").json()["authenticated"] is True


def test_bootstrap_is_rejected_once_an_owner_exists(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    again = TestClient(app)
    again.cookies.clear()
    res = again.post("/auth/bootstrap", json={"username": "attacker", "password": PW})
    assert res.status_code == 409
    assert again.get("/nodes").status_code == 401


def test_bootstrap_validates_username_and_password(fresh):
    assert fresh.post("/auth/bootstrap", json={"username": "a b", "password": PW}).status_code == 422
    assert (
        fresh.post("/auth/bootstrap", json={"username": "owner", "password": "short"}).status_code
        == 422
    )


# ── C. 세션 쿠키 계약 ──


def test_session_token_is_httponly_cookie_and_never_in_the_body(fresh):
    res = fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    raw_cookie = res.headers["set-cookie"]
    assert "HttpOnly" in raw_cookie
    assert "SameSite=lax" in raw_cookie.replace("samesite", "SameSite")
    assert "Path=/" in raw_cookie
    # 본문에는 토큰도 비밀번호도 없다
    body = res.text
    token = fresh.cookies.get(SESSION_COOKIE_NAME)
    assert token and token not in body
    assert PW not in body
    assert "password" not in res.json()


def test_secure_flag_is_off_by_default_and_opt_in_by_env(fresh, monkeypatch):
    plain = fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    assert "Secure" not in plain.headers["set-cookie"]

    monkeypatch.setenv("SWING_TRADER_COOKIE_SECURE", "1")
    secure = fresh.post("/auth/login", json={"username": "owner", "password": PW})
    assert "Secure" in secure.headers["set-cookie"]


def test_login_rejects_wrong_credentials_without_revealing_which(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    fresh.cookies.clear()
    wrong_pw = fresh.post("/auth/login", json={"username": "owner", "password": "nope1234"})
    no_user = fresh.post("/auth/login", json={"username": "ghost", "password": PW})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json()["detail"] == no_user.json()["detail"]


def test_logout_invalidates_the_session_server_side(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    stolen = fresh.cookies.get(SESSION_COOKIE_NAME)
    assert fresh.post("/auth/logout").status_code == 200

    # 쿠키를 훔쳐 두었어도 서버가 세션을 지웠으므로 통하지 않는다
    replay = TestClient(app)
    replay.cookies.set(SESSION_COOKIE_NAME, stolen)
    assert replay.get("/nodes").status_code == 401


def test_login_state_survives_a_new_client_with_the_same_cookie(fresh):
    """새로고침(새 연결)에도 로그인 상태가 유지된다."""
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    token = fresh.cookies.get(SESSION_COOKIE_NAME)
    reloaded = TestClient(app)
    reloaded.cookies.set(SESSION_COOKIE_NAME, token)
    assert reloaded.get("/auth/state").json()["authenticated"] is True


# ── 사용자 관리 (소유자 전용) ──


def test_owner_can_create_and_delete_members(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    created = fresh.post("/auth/users", json={"username": "Mate", "password": PW})
    assert created.status_code == 201
    assert created.json() == {
        "id": "mate",
        "username": "Mate",
        "role": "member",
        "created_at": created.json()["created_at"],
        "disabled": False,
    }
    assert [u["id"] for u in fresh.get("/auth/users").json()] == ["mate", "owner"]
    assert fresh.delete("/auth/users/mate").status_code == 204
    assert [u["id"] for u in fresh.get("/auth/users").json()] == ["owner"]


def test_owner_cannot_be_deleted_or_disabled(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    assert fresh.delete("/auth/users/owner").status_code == 409
    assert fresh.patch("/auth/users/owner", json={"disabled": True}).status_code == 409


def test_disabling_a_member_kills_their_live_session(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    fresh.post("/auth/users", json={"username": "mate", "password": PW})

    mate = TestClient(app)
    mate.cookies.clear()
    mate.post("/auth/login", json={"username": "mate", "password": PW})
    assert mate.get("/nodes").status_code == 200

    fresh.patch("/auth/users/mate", json={"disabled": True})
    assert mate.get("/nodes").status_code == 401


def test_patching_a_missing_user_is_404_like_delete(fresh):
    """없는 사용자 = "그런 게 없다"(404). 이전에는 `except AccountError`가 먼저
    삼켜 detail이 예외 문자열(=user id)뿐인 422가 나갔다 (감사 F-3).
    같은 라우터의 DELETE와 답이 같아야 한다.
    """
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})

    disabled = fresh.patch("/auth/users/nope", json={"disabled": True})
    pw_change = fresh.patch("/auth/users/nope", json={"password": PW})

    assert disabled.status_code == 404
    assert pw_change.status_code == 404
    assert disabled.json()["detail"] == "사용자를 찾을 수 없습니다."
    assert fresh.delete("/auth/users/nope").status_code == 404


def test_duplicate_username_is_409(fresh):
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    assert fresh.post("/auth/users", json={"username": "OWNER", "password": PW}).status_code == 409


# ── 손상 저장소 ──


def test_corrupt_user_store_locks_the_app_instead_of_opening_bootstrap(monkeypatch, tmp_path):
    """빈 저장소로 '회복'하면 아무나 소유자를 만들 수 있게 된다 — 잠근다."""
    root = tmp_path / "acc"
    root.mkdir()
    (root / "users.json").write_text("{ broken", encoding="utf-8")
    monkeypatch.setattr(app.state, "accounts", AccountService(root))

    client = TestClient(app)
    client.cookies.clear()
    state = client.get("/auth/state").json()
    assert state["bootstrap_required"] is False
    assert state["locked_reason"]
    assert client.post("/auth/bootstrap", json={"username": "x", "password": PW}).status_code == 422
    assert client.get("/nodes").status_code == 401


# ── 자기 비밀번호 변경 (POST /auth/password) ──


NEW_PW = "changed-pass-5678"


def test_logged_in_user_can_change_own_password(fresh):
    """현재 비밀번호 확인 → 변경. 이후 옛 비번은 죽고 새 비번으로 로그인된다.

    본인 세션은 유지된다(응답이 새 세션 쿠키를 재발급) — 다른 기기만 쫓아내는
    것이 목적이지, 방금 비밀번호를 바꾼 사람을 로그아웃시키는 게 아니다.
    """
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})

    res = fresh.post(
        "/auth/password", json={"current_password": PW, "new_password": NEW_PW}
    )
    assert res.status_code == 200
    assert res.json()["id"] == "owner"

    # 본인 세션 유지 — 재로그인 없이 데이터 라우트가 계속 열린다
    assert fresh.get("/nodes").status_code == 200

    # 옛 비밀번호는 죽었고 새 비밀번호로 로그인된다
    other = TestClient(app)
    other.cookies.clear()
    assert other.post("/auth/login", json={"username": "owner", "password": PW}).status_code == 401
    assert (
        other.post("/auth/login", json={"username": "owner", "password": NEW_PW}).status_code == 200
    )


def test_wrong_current_password_is_401_and_changes_nothing(fresh):
    """본인 확인 실패 — 비밀번호도 세션도 그대로다."""
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})

    res = fresh.post(
        "/auth/password", json={"current_password": "wrong-pass-999", "new_password": NEW_PW}
    )
    assert res.status_code == 401
    assert "현재 비밀번호" in res.json()["detail"]

    # 아무것도 안 바뀌었다 — 기존 세션 유지, 기존 비밀번호로 여전히 로그인
    assert fresh.get("/nodes").status_code == 200
    other = TestClient(app)
    other.cookies.clear()
    assert other.post("/auth/login", json={"username": "owner", "password": PW}).status_code == 200


def test_weak_new_password_is_422_and_keeps_sessions(fresh):
    """새 비밀번호 검증은 세션을 건드리기 전에 — 실패했는데 로그아웃되면 안 된다."""
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})

    res = fresh.post("/auth/password", json={"current_password": PW, "new_password": "short"})
    assert res.status_code == 422
    assert fresh.get("/nodes").status_code == 200
    other = TestClient(app)
    other.cookies.clear()
    assert other.post("/auth/login", json={"username": "owner", "password": PW}).status_code == 200


def test_change_revokes_other_device_sessions(fresh):
    """변경 성공 시 다른 기기(폰 등) 세션은 전부 죽는다 — 탈취 대응 경로 계승."""
    fresh.post("/auth/bootstrap", json={"username": "owner", "password": PW})
    phone = TestClient(app)
    phone.cookies.clear()
    phone.post("/auth/login", json={"username": "owner", "password": PW})
    assert phone.get("/nodes").status_code == 200

    assert (
        fresh.post(
            "/auth/password", json={"current_password": PW, "new_password": NEW_PW}
        ).status_code
        == 200
    )

    assert phone.get("/nodes").status_code == 401  # 다른 기기는 쫓겨났다
    assert fresh.get("/nodes").status_code == 200  # 본인 기기는 유지


def test_change_password_requires_login(fresh):
    assert (
        fresh.post(
            "/auth/password", json={"current_password": PW, "new_password": NEW_PW}
        ).status_code
        == 401
    )
