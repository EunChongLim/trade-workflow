"""런타임 API 키 REST — 소유자 전용, 마스킹 목록, os.environ 핫 반영."""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from swing_trader.api.settings import router as settings_router
from swing_trader.env_keys import EnvKeyStore

from ..conftest import scoped_app


def _app(tmp_path):
    app, _stores = scoped_app(settings_router, root=tmp_path)
    app.state.env_keys = EnvKeyStore(tmp_path / "env_keys.json")
    return app


def test_put_list_delete_roundtrip(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_API_DYN", raising=False)
    c = TestClient(_app(tmp_path))
    r = c.put("/settings/env-keys", json={"name": "TEST_API_DYN", "value": "secret1234"})
    assert r.status_code == 200
    assert r.json() == [
        {"name": "TEST_API_DYN", "preview": "****1234", "source": "store",
         "overrides_dotenv": False}
    ]
    assert os.environ["TEST_API_DYN"] == "secret1234"  # 핫 반영

    assert c.get("/settings/env-keys").json() == [
        {"name": "TEST_API_DYN", "preview": "****1234", "source": "store",
         "overrides_dotenv": False}
    ]
    assert c.delete("/settings/env-keys/TEST_API_DYN").json() == []
    assert "TEST_API_DYN" not in os.environ


def test_get_lists_dotenv_keys_and_delete_of_dotenv_key_is_404(tmp_path):
    """설정 화면이 .env의 기존 키도 보여준다(출처 라벨) — "키가 없다"로 읽혀
    유효한 키를 덮어쓰는 실사고 재발 방지. .env 키는 스토어에 없으므로
    DELETE 대상은 아니다(404) — 삭제는 스토어 항목에만 있다."""
    dotenv = tmp_path / ".env"
    dotenv.write_text("NAVER_API_T=dotenv-value-7777\n", encoding="utf-8")
    app, _stores = scoped_app(settings_router, root=tmp_path)
    app.state.env_keys = EnvKeyStore(tmp_path / "env_keys.json", dotenv_path=dotenv)
    c = TestClient(app)

    assert c.get("/settings/env-keys").json() == [
        {"name": "NAVER_API_T", "preview": "****7777", "source": "dotenv",
         "overrides_dotenv": False}
    ]
    assert c.delete("/settings/env-keys/NAVER_API_T").status_code == 404


def test_validation_and_forbidden(tmp_path):
    c = TestClient(_app(tmp_path))
    assert c.put("/settings/env-keys", json={"name": "bad name", "value": "v"}).status_code == 422
    # ADR 0010 — OAuth 강제와 충돌하는 키는 등록 거부
    r = c.put("/settings/env-keys", json={"name": "ANTHROPIC_API_KEY", "value": "sk"})
    assert r.status_code == 422
    assert "OAuth" in r.json()["detail"]
    assert c.delete("/settings/env-keys/NOPE").status_code == 404


def test_successful_change_notifies_kis_reload(tmp_path, monkeypatch):
    """성공한 PUT/DELETE마다 바뀐 키 이름이 KIS 핫리로드 배선에 전달된다.

    KIS 여부 필터링은 kis_reload 모듈의 몫(tests/test_kis_reload.py) — 여기서는
    "성공한 변경 뒤, os.environ 반영이 끝난 시점에 불린다"는 순서 계약만 본다.
    """
    # PUT이 os.environ을 직접 덮으므로 monkeypatch로 원상복구를 보장한다.
    monkeypatch.setenv("KIS_DATA_APP_KEY", "before-key")
    calls: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        "swing_trader.api.settings.maybe_reload_kis",
        lambda app, name: calls.append((name, os.environ.get("KIS_DATA_APP_KEY"))),
    )
    c = TestClient(_app(tmp_path))

    r = c.put(
        "/settings/env-keys",
        json={"name": "KIS_DATA_APP_KEY", "value": "hot-key-1234"},
    )
    assert r.status_code == 200
    # 저장·os.environ 반영이 끝난 **뒤에** 불린다 — 재조립이 새 값을 읽는 순서.
    assert calls == [("KIS_DATA_APP_KEY", "hot-key-1234")]

    assert c.delete("/settings/env-keys/KIS_DATA_APP_KEY").status_code == 200
    assert [name for name, _ in calls] == ["KIS_DATA_APP_KEY", "KIS_DATA_APP_KEY"]


def test_failed_change_does_not_notify_kis_reload(tmp_path, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "swing_trader.api.settings.maybe_reload_kis",
        lambda app, name: calls.append(name),
    )
    c = TestClient(_app(tmp_path))

    assert c.put(
        "/settings/env-keys", json={"name": "bad name", "value": "v"}
    ).status_code == 422
    assert c.delete("/settings/env-keys/KIS_DATA_APP_KEY").status_code == 404
    assert calls == []


def test_member_forbidden(tmp_path, as_member):
    app = _app(tmp_path)
    c = as_member(TestClient(app))
    assert c.get("/settings/env-keys").status_code == 403
    assert c.put(
        "/settings/env-keys", json={"name": "X_KEY", "value": "v"}
    ).status_code == 403
    assert c.delete("/settings/env-keys/X_KEY").status_code == 403
