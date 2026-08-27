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
    assert r.json() == [{"name": "TEST_API_DYN", "preview": "****1234"}]
    assert os.environ["TEST_API_DYN"] == "secret1234"  # 핫 반영

    assert c.get("/settings/env-keys").json() == [
        {"name": "TEST_API_DYN", "preview": "****1234"}
    ]
    assert c.delete("/settings/env-keys/TEST_API_DYN").json() == []
    assert "TEST_API_DYN" not in os.environ


def test_validation_and_forbidden(tmp_path):
    c = TestClient(_app(tmp_path))
    assert c.put("/settings/env-keys", json={"name": "bad name", "value": "v"}).status_code == 422
    # ADR 0010 — OAuth 강제와 충돌하는 키는 등록 거부
    r = c.put("/settings/env-keys", json={"name": "ANTHROPIC_API_KEY", "value": "sk"})
    assert r.status_code == 422
    assert "OAuth" in r.json()["detail"]
    assert c.delete("/settings/env-keys/NOPE").status_code == 404


def test_member_forbidden(tmp_path, as_member):
    app = _app(tmp_path)
    c = as_member(TestClient(app))
    assert c.get("/settings/env-keys").status_code == 403
    assert c.put(
        "/settings/env-keys", json={"name": "X_KEY", "value": "v"}
    ).status_code == 403
    assert c.delete("/settings/env-keys/X_KEY").status_code == 403
