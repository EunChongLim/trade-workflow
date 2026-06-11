"""설정 API — GET 현재 K / PUT 검증+저장+공유 클라이언트 적용 (ADR 0004).

라우터를 fake 경계(SettingsStore tmp + set_limit 기록 클라이언트)로 격리
검증 — lifespan 배선(슬라이스 8)과 독립.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from swing_trader.api.settings import router as settings_router
from swing_trader.settings import SettingsStore


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def set_limit(self, k: int) -> None:
        self.calls.append(k)


def _app(tmp_path):
    app = FastAPI()
    app.include_router(settings_router)
    app.state.settings = SettingsStore(tmp_path / "settings.json")
    app.state.kis_client = _FakeClient()
    return app


def test_get_returns_default_then_persisted(tmp_path):
    from swing_trader.settings import DEFAULT_CHAT_MODEL
    app = _app(tmp_path)
    c = TestClient(app)
    # 저장소 비어 있음 → 기본값
    state = c.get("/settings").json()
    assert state["max_inflight"] == 2
    assert state["chat_model"] == DEFAULT_CHAT_MODEL
    # PUT → 저장 + 공유 클라이언트 적용 + 응답에 새 값
    r = c.put("/settings", json={"max_inflight": 4})
    assert r.status_code == 200
    resp = r.json()
    assert resp["max_inflight"] == 4
    assert resp["chat_model"] == DEFAULT_CHAT_MODEL
    assert app.state.kis_client.calls == [4]
    assert c.get("/settings").json()["max_inflight"] == 4
    # 디스크 영속 — 새 인스턴스가 재로드
    assert SettingsStore(tmp_path / "settings.json").get("max_inflight", 2) == 4


def test_put_invalid_is_rejected_and_does_not_apply_or_persist(tmp_path):
    from swing_trader.settings import DEFAULT_CHAT_MODEL
    app = _app(tmp_path)
    c = TestClient(app)
    for bad in (0, -1, 2.5, "3", True):
        r = c.put("/settings", json={"max_inflight": bad})
        assert r.status_code == 422, f"{bad!r} should be rejected"
    # 저장·적용 모두 일어나지 않음 — 여전히 기본값
    state = c.get("/settings").json()
    assert state["max_inflight"] == 2
    assert state["chat_model"] == DEFAULT_CHAT_MODEL
    assert app.state.kis_client.calls == []


def test_chat_model_put_and_persist(tmp_path):
    """chat_model PUT — 저장소 영속, KIS 클라이언트 미영향."""
    from swing_trader.settings import DEFAULT_CHAT_MODEL
    app = _app(tmp_path)
    c = TestClient(app)
    # 빈 문자열 거부
    assert c.put("/settings", json={"chat_model": ""}).status_code == 422
    # 정상 변경
    r = c.put("/settings", json={"chat_model": "claude-opus-4-5"})
    assert r.status_code == 200
    assert r.json()["chat_model"] == "claude-opus-4-5"
    assert app.state.kis_client.calls == []  # KIS 클라이언트는 미영향
    assert SettingsStore(tmp_path / "settings.json").get("chat_model", DEFAULT_CHAT_MODEL) == "claude-opus-4-5"


def test_get_includes_chat_turn_timeout_default(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    s = c.get("/settings").json()
    assert s["chat_turn_timeout_sec"] == 600


def test_put_chat_turn_timeout_persists(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    res = c.put("/settings", json={"chat_turn_timeout_sec": 120})
    assert res.status_code == 200 and res.json()["chat_turn_timeout_sec"] == 120
    assert c.get("/settings").json()["chat_turn_timeout_sec"] == 120


def test_put_chat_turn_timeout_rejects_out_of_range(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.put("/settings", json={"chat_turn_timeout_sec": 5}).status_code == 422
    assert c.put("/settings", json={"chat_turn_timeout_sec": 3601}).status_code == 422
