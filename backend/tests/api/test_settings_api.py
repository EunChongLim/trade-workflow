"""설정 API — GET 현재 K / PUT 검증+저장+공유 클라이언트 적용 (ADR 0004).

라우터를 fake 경계(SettingsStore tmp + set_limit 기록 클라이언트)로 격리
검증 — lifespan 배선(슬라이스 8)과 독립.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from swing_trader.api.settings import router as settings_router
from swing_trader.settings import SettingsStore

from ..conftest import TEST_OWNER_USERNAME, scoped_app

TEST_OWNER_ID = TEST_OWNER_USERNAME.lower()


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def set_limit(self, k: int) -> None:
        self.calls.append(k)


def _app(tmp_path):
    """이슈 14 C항 — 전역(max_inflight)과 개인(chat_*) 저장소가 **다른 파일**이다."""
    app, _ = scoped_app(settings_router, root=tmp_path)
    app.state.settings = SettingsStore(tmp_path / "settings.json")
    app.state.kis_client = _FakeClient()
    return app


def _personal_settings_path(tmp_path) -> "Path":
    """소유자 개인 설정 파일 — scoped_app이 `<root>/cache/users/<id>/`에 만든다."""
    return tmp_path / "cache" / "users" / TEST_OWNER_ID / "settings.json"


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
    # chat_model은 **개인 파일**에 저장된다 — 전역 settings.json이 아니다.
    assert SettingsStore(_personal_settings_path(tmp_path)).get(
        "chat_model", DEFAULT_CHAT_MODEL
    ) == "claude-opus-4-5"
    assert SettingsStore(tmp_path / "settings.json").get("chat_model") is None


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


# ── 자동매매 알림 대상 (이슈 D) ──────────────────────────────────────────────
#
# 리뷰어 실측: 설정 파일에도 .env에도 chat_id가 없어 **모든 알림이 "생략" 한
# 줄로 끝나고 있었다**. 여기서 지키는 것은 넷이다.
#   1. 화면이 chat_id를 넣고 읽을 수 있다 (마스킹 없음 — 비밀이 아니다).
#   2. 봇 **토큰** 값은 어떤 경로로도 응답에 실리지 않는다.
#   3. 거래 평면이라 소유자만 — 멤버 응답에는 섹션 자체가 없고 PUT은 403.
#   4. [테스트 전송]은 **명시 호출에서만** 실제로 보낸다.

_NOTIFY_TEST_PATH = "/settings/autotrade-notify/test"


def _clear_notify_env(monkeypatch):
    from swing_trader.autotrade.report import ENV_CHAT_ID

    monkeypatch.delenv(ENV_CHAT_ID, raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)


def test_notify_state_reports_off_when_nothing_is_configured(tmp_path, monkeypatch):
    _clear_notify_env(monkeypatch)
    c = TestClient(_app(tmp_path))
    n = c.get("/settings").json()["autotrade_notify"]
    assert n["chat_id"] == "" and n["env_chat_id"] == ""
    # "알림이 꺼져 있다"를 화면이 말할 수 있는 단일 근거.
    assert n["effective_chat_id"] == "" and n["source"] is None
    assert n["bot_token_set"] is False


def test_notify_chat_id_round_trips_and_persists(tmp_path, monkeypatch):
    from swing_trader.autotrade.report import SETTING_KEY_CHAT_ID

    _clear_notify_env(monkeypatch)
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put("/settings", json={"autotrade_notify_chat_id": " -1001234567890 "})
    assert r.status_code == 200
    n = r.json()["autotrade_notify"]
    assert n["chat_id"] == "-1001234567890"  # 공백 정규화
    assert n["effective_chat_id"] == "-1001234567890" and n["source"] == "setting"
    # 전역 파일에 영속 — 자동매매 잡이 읽는 바로 그 키
    assert SettingsStore(tmp_path / "settings.json").get(SETTING_KEY_CHAT_ID) == (
        "-1001234567890"
    )
    assert c.get("/settings").json()["autotrade_notify"]["chat_id"] == "-1001234567890"


def test_notify_chat_id_can_be_cleared_to_turn_notifications_off(tmp_path, monkeypatch):
    _clear_notify_env(monkeypatch)
    c = TestClient(_app(tmp_path))
    c.put("/settings", json={"autotrade_notify_chat_id": "123456"})
    r = c.put("/settings", json={"autotrade_notify_chat_id": ""})
    assert r.status_code == 200
    assert r.json()["autotrade_notify"]["effective_chat_id"] == ""


def test_notify_chat_id_rejects_malformed_values(tmp_path, monkeypatch):
    _clear_notify_env(monkeypatch)
    c = TestClient(_app(tmp_path))
    for bad in ("hello", "12 34", "@ab"):
        assert c.put("/settings", json={"autotrade_notify_chat_id": bad}).status_code == 422
    assert c.get("/settings").json()["autotrade_notify"]["chat_id"] == ""


def test_env_is_a_fallback_and_the_setting_always_wins(tmp_path, monkeypatch):
    from swing_trader.autotrade.report import ENV_CHAT_ID

    _clear_notify_env(monkeypatch)
    monkeypatch.setenv(ENV_CHAT_ID, "555")
    c = TestClient(_app(tmp_path))
    n = c.get("/settings").json()["autotrade_notify"]
    assert (n["env_chat_id"], n["effective_chat_id"], n["source"]) == ("555", "555", "env")
    c.put("/settings", json={"autotrade_notify_chat_id": "999"})
    n = c.get("/settings").json()["autotrade_notify"]
    # 방금 화면에서 만진 값이 조용히 무시되는 것이 최악 — 설정이 이긴다.
    assert (n["env_chat_id"], n["effective_chat_id"], n["source"]) == ("555", "999", "setting")


def test_bot_token_presence_is_reported_but_never_its_value(tmp_path, monkeypatch):
    _clear_notify_env(monkeypatch)
    secret = "123456:AA-Very_Secret_Token"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", secret)
    c = TestClient(_app(tmp_path))
    body = c.get("/settings").text
    assert c.get("/settings").json()["autotrade_notify"]["bot_token_set"] is True
    assert secret not in body


def test_member_neither_sees_nor_sets_the_notify_channel(tmp_path, monkeypatch, as_member):
    _clear_notify_env(monkeypatch)
    app = _app(tmp_path)
    member = as_member(TestClient(app))
    # 거래 평면이라 응답에 섹션 자체가 없다
    assert member.get("/settings").json()["autotrade_notify"] is None
    # 조용히 무시하지 않는다 — 바꾼 줄 알고 있는 것이 더 나쁘다
    r = member.put("/settings", json={"autotrade_notify_chat_id": "123456"})
    assert r.status_code == 403
    assert SettingsStore(tmp_path / "settings.json").get("autotrade_notify_chat_id") is None
    # 소유자 전용 라우트 — 테스트 전송도 막힌다
    assert member.post(_NOTIFY_TEST_PATH).status_code == 403


def test_test_send_without_a_target_explains_instead_of_sending(tmp_path, monkeypatch):
    _clear_notify_env(monkeypatch)
    sent: list = []
    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message_detailed",
        lambda *a: sent.append(a),
    )
    c = TestClient(_app(tmp_path))
    body = c.post(_NOTIFY_TEST_PATH).json()
    assert body["ok"] is False and body["reason"] == "no_chat_id"
    assert sent == []  # 보낼 곳이 없으면 호출조차 하지 않는다


def test_test_send_uses_the_resolved_target_and_relays_the_reason(tmp_path, monkeypatch):
    from swing_trader.nodes.library.notify import TelegramSendResult

    _clear_notify_env(monkeypatch)
    calls: list[tuple] = []

    def fake(chat_id, text):
        calls.append((chat_id, text))
        return TelegramSendResult(False, "bad_chat_id", "텔레그램이 거부했습니다 …")

    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message_detailed", fake
    )
    c = TestClient(_app(tmp_path))
    c.put("/settings", json={"autotrade_notify_chat_id": "424242"})
    body = c.post(_NOTIFY_TEST_PATH).json()

    assert [x[0] for x in calls] == ["424242"]
    assert "자동매매" in calls[0][1]  # 진짜 알림과 같은 채널로 가는 안내 문구
    assert body["ok"] is False and body["reason"] == "bad_chat_id"
    assert body["chat_id"] == "424242" and "거부" in body["detail"]


def test_test_send_is_never_triggered_by_reading_or_saving_settings(tmp_path, monkeypatch):
    """⚠️ 실제 텔레그램 전송이라 **명시 버튼에서만** 나가야 한다."""
    _clear_notify_env(monkeypatch)
    sent: list = []
    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message_detailed",
        lambda *a: sent.append(a),
    )
    c = TestClient(_app(tmp_path))
    c.get("/settings")
    c.put("/settings", json={"autotrade_notify_chat_id": "424242"})
    c.get("/settings")
    assert sent == []
