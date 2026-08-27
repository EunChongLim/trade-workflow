"""AI 패널 API — history/reset/restore-snapshot + WS 채팅 (fake 어댑터)."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.main import app
from swing_trader.nodes.pipeline import PipelineSpec
from swing_trader.workspaces import WorkspaceStore

from ..conftest import TEST_OWNER_USERNAME, scoped_app

TEST_OWNER_ID = TEST_OWNER_USERNAME.lower()


def _stores(app_):
    """이슈 14 — 대화·워크스페이스·스냅샷이 전부 **사용자별**이다.

    라우트가 보는 것과 같은 인스턴스를 꺼내 갈아 끼운다(전역 `app.state`를
    덮던 자리). 갈아 끼운 것이 실제로 쓰이지 않으면 테스트가 그 자리에서 깨진다.
    """
    return app_.state.user_stores.for_user(TEST_OWNER_ID, is_owner=True)


class FakeAdapter:
    async def send(self, text, *, workspace, conversation):
        yield ChatEvent(type="assistant_text", text=f"echo:{text}")
        yield ChatEvent(type="action", action={"kind": "issue_created", "path": "x", "title": "t"})
        yield ChatEvent(type="done")

    async def reset(self, workspace, conversation=None): ...


@pytest.fixture
def client(tmp_path):
    with TestClient(app) as c:
        # 소유자의 저장소 묶음을 테스트 격리용으로 덮어쓴다 (autouse 픽스처가
        # 레지스트리 뿌리를 이미 tmp로 옮겨 뒀다 — 실 `.cache/` 무접촉)
        st = _stores(c.app)
        st.chat_manager = ChatSessionManager(FakeAdapter(), log_dir=tmp_path / "chat")
        st.workspaces = WorkspaceStore(tmp_path / "ws")
        st.snapshots = WorkspaceSnapshotStore(tmp_path / "snap")
        yield c


def test_ws_chat_roundtrip(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "안녕", "context": {"workspace": "user/mine"}})
        e1 = ws.receive_json()
        assert e1["type"] == "assistant_text" and e1["text"].startswith("echo:")
        e2 = ws.receive_json()
        assert e2["type"] == "action" and e2["action"]["kind"] == "issue_created"
        assert ws.receive_json()["type"] == "done"


def test_ws_chat_multiple_turns_one_connection(client):
    with client.websocket_connect("/ws/chat") as ws:
        for _ in range(2):
            ws.send_json({"text": "hi"})
            while ws.receive_json()["type"] != "done":
                pass  # 한 연결에서 두 턴이 모두 done까지 진행


def test_history_and_reset(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "hi", "context": {"workspace": "user/mine"}})
        while ws.receive_json()["type"] != "done":
            pass
    hist = client.get("/chat/history", params={"workspace": "user/mine"}).json()
    assert len(hist) == 2
    client.post("/chat/reset", json={"workspace": "user/mine"})
    assert client.get("/chat/history", params={"workspace": "user/mine"}).json() == []


def test_history_and_reset_default_to_draft(client):
    """workspace 파라미터 생략 시 draft 스레드 기본 — Query/Body 기본값 경로."""
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "hi"})  # context 없음 = draft
        while ws.receive_json()["type"] != "done":
            pass
    hist = client.get("/chat/history").json()
    assert len(hist) == 2
    client.post("/chat/reset")
    assert client.get("/chat/history").json() == []


def test_events_echo_workspace(client):
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "안녕", "context": {"workspace": "user/mine"}})
        e1 = ws.receive_json()
        assert e1["workspace"] == "user/mine"
        while ws.receive_json()["type"] != "done":
            pass


def test_history_rejects_invalid_workspace(client):
    assert client.get("/chat/history", params={"workspace": "etc/x"}).status_code == 422
    assert client.post("/chat/reset", json={"workspace": "../evil"}).status_code == 422


class SlowAdapter:
    """cancel 검증용 — 이벤트 사이에 대기."""

    def __init__(self):
        self.cancelled = False

    async def send(self, text, *, workspace, conversation):
        try:
            yield ChatEvent(type="assistant_text", text="chunk1")
            await asyncio.sleep(30)  # cancel이 오면 여기서 중단 신호 수신
            yield ChatEvent(type="assistant_text", text="chunk2")
        except (GeneratorExit, asyncio.CancelledError):
            # 실측: dual-pump의 next_ev 태스크 cancel은 CancelledError를 주입하고
            # (소비자 aclose 경로면 GeneratorExit) — 둘 다 "중단 신호"다.
            # 실어댑터(agent.py)는 finally 기반 produce-cancel이라 어느 쪽이든 SDK 정리.
            self.cancelled = True
            raise

    async def reset(self, workspace, conversation=None): ...


def test_ws_cancel_mid_turn_stops_and_allows_next_turn(tmp_path):
    adapter = SlowAdapter()
    manager = ChatSessionManager(adapter, log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        _stores(c.app).chat_manager = manager
        try:
            with c.websocket_connect("/ws/chat") as ws:
                ws.send_json({"text": "긴 작업", "context": {"workspace": "draft"}})
                assert ws.receive_json()["type"] == "assistant_text"
                ws.send_json({"type": "cancel"})
                # cancelled 이벤트 수신 (그 전에 도착한 이벤트는 스킵)
                while True:
                    ev = ws.receive_json()
                    if ev["type"] == "cancelled":
                        break
                assert adapter.cancelled
                # 같은 연결에서 다음 턴이 가능해야 한다 (lock 해제 검증) — SlowAdapter는
                # scripts가 없으니 두 번째 턴은 다시 chunk1 yield 후 대기 → 한 이벤트만 받고 종료
                ws.send_json({"text": "다음 턴", "context": {"workspace": "draft"}})
                assert ws.receive_json()["type"] == "assistant_text"
                # **두 번째 턴을 띄운 채 나가지 않는다** — SlowAdapter는 여기서 30초를
                # 자고 있고, 그대로 컨텍스트를 빠져나가면 TestClient의 포털이 그 태스크를
                # 취소하면서 CancelledError가 teardown 밖으로 새어 나온다(실측 flake
                # ~10%). 검증이 끝난 턴은 검증 안에서 접는다.
                ws.send_json({"type": "cancel"})
                while ws.receive_json()["type"] != "cancelled":
                    pass
        finally:
            _stores(c.app).chat_manager = None


# ── 대화 다중화 API (.scratch/ai-panel-conversations/01) ─────────────────────

def test_conversation_lifecycle_over_api(client):
    # 새대화 생성 → active
    created = client.post("/chat/conversations", json={"workspace": "draft"})
    assert created.status_code == 200
    cid = created.json()["id"]
    listing = client.get("/chat/conversations", params={"workspace": "draft"}).json()
    assert listing["active"] == cid
    assert [c["id"] for c in listing["conversations"]] == [cid]

    # WS로 그 대화에 send (context.conversation 명시) → 이벤트에 conversation echo
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "안녕", "context": {"workspace": "draft", "conversation": cid}})
        e1 = ws.receive_json()
        assert e1["workspace"] == "draft" and e1["conversation"] == cid
        while ws.receive_json()["type"] != "done":
            pass

    # conversation_id 명시 히스토리 조회
    hist = client.get(
        "/chat/history", params={"workspace": "draft", "conversation_id": cid}
    ).json()
    assert len(hist) == 2

    # 두 번째 대화 생성 → 목록 2개, 기본 history는 새(빈) 대화
    cid2 = client.post("/chat/conversations", json={"workspace": "draft"}).json()["id"]
    assert client.get("/chat/history", params={"workspace": "draft"}).json() == []

    # 이전 대화 선택(select) → 기본 history가 이전 대화로 복귀
    sel = client.post(
        "/chat/conversations/select",
        json={"workspace": "draft", "conversation_id": cid},
    )
    assert sel.status_code == 200
    assert len(client.get("/chat/history", params={"workspace": "draft"}).json()) == 2

    # 삭제 → 목록에서 사라짐
    dele = client.delete(f"/chat/conversations/{cid2}", params={"workspace": "draft"})
    assert dele.status_code == 200
    listing = client.get("/chat/conversations", params={"workspace": "draft"}).json()
    assert [c["id"] for c in listing["conversations"]] == [cid]


def test_conversation_move_over_api(client):
    """[열기] 동반 이동 — 대화가 새 캔버스로 옮겨지고 그쪽 active가 된다."""
    cid = client.post("/chat/conversations", json={"workspace": "draft"}).json()["id"]
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"text": "만들어줘", "context": {"workspace": "draft", "conversation": cid}})
        while ws.receive_json()["type"] != "done":
            pass

    moved = client.post(
        "/chat/conversations/move",
        json={
            "from_workspace": "draft",
            "to_workspace": "claude/new-flow",
            "conversation_id": cid,
        },
    )
    assert moved.status_code == 200
    assert moved.json()["id"] == cid
    # 대상 캔버스에서 active + 히스토리 이어짐
    listing = client.get(
        "/chat/conversations", params={"workspace": "claude/new-flow"}
    ).json()
    assert listing["active"] == cid
    assert len(
        client.get("/chat/history", params={"workspace": "claude/new-flow"}).json()
    ) == 2
    # 원 캔버스는 비었다
    assert client.get("/chat/conversations", params={"workspace": "draft"}).json()[
        "conversations"
    ] == []

    # 모르는 대화 404, 이물 키 422
    assert client.post(
        "/chat/conversations/move",
        json={"from_workspace": "draft", "to_workspace": "user/a",
              "conversation_id": "cNOPE"},
    ).status_code == 404
    assert client.post(
        "/chat/conversations/move",
        json={"from_workspace": "etc/x", "to_workspace": "user/a",
              "conversation_id": cid},
    ).status_code == 422


def test_conversation_api_validation(client):
    # 이물 workspace/conversation_id — 422
    assert client.get("/chat/conversations", params={"workspace": "etc/x"}).status_code == 422
    assert client.post(
        "/chat/conversations/select",
        json={"workspace": "draft", "conversation_id": "../evil"},
    ).status_code == 422
    assert client.get(
        "/chat/history", params={"workspace": "draft", "conversation_id": "../evil"}
    ).status_code == 422
    # 존재하지 않는 대화 select/delete — 404
    assert client.post(
        "/chat/conversations/select",
        json={"workspace": "draft", "conversation_id": "cNOPE"},
    ).status_code == 404
    assert client.delete(
        "/chat/conversations/cNOPE", params={"workspace": "draft"}
    ).status_code == 404


def test_restore_snapshot_endpoint(client):
    store: WorkspaceStore = _stores(client.app).workspaces
    snaps: WorkspaceSnapshotStore = _stores(client.app).snapshots
    spec_a = PipelineSpec.model_validate(
        {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []})
    store.put("user", "w1", spec=spec_a)
    snaps.save(store.get("user", "w1"))
    store.put("user", "w1", spec=PipelineSpec.model_validate(
        {"nodes": [{"id": "b", "type": "t", "params": {}}], "edges": []}))
    res = client.post("/chat/restore-snapshot", json={"namespace": "user", "name": "w1"})
    assert res.status_code == 200
    assert store.get("user", "w1").spec.nodes[0].id == "a"
    res2 = client.post("/chat/restore-snapshot", json={"namespace": "user", "name": "w1"})
    assert res2.status_code == 404  # 더 이상 스냅샷 없음


# ── Claude 연결 API (.scratch/ai-panel-conversations/04) ─────────────────────

class FakeAuth:
    def __init__(self):
        self.saved: list[str] = []
        self.cleared = 0
        self.opened: list[str] = []
        self.verified = 0
        self._token = False
        self.console_supported = True

    def _base(self):
        return {
            "connected": True,
            "detail": "로그인됨",
            "token_saved": self._token,
            "logged_in": True,
            "verified": None,
            "account": {"email": "me@example.com", "org_name": "org",
                        "subscription_type": "max", "auth_method": "claude.ai"},
            "console_supported": self.console_supported,
        }

    def status(self):
        return self._base()

    def verify(self):
        self.verified += 1
        return self._base() | {"verified": True, "detail": "연결됨 — 실제 호출 확인"}

    def save_token(self, token):
        if " " in token:
            raise ValueError("bad")
        self.saved.append(token)
        self._token = True

    def clear_token(self):
        self.cleared += 1
        self._token = False

    def open_login_window(self, mode):
        if mode not in ("login", "setup-token"):
            raise ValueError("bad mode")
        if not self.console_supported:
            raise RuntimeError("콘솔 미지원")
        self.opened.append(mode)


@pytest.fixture
def auth_client(client):
    client.app.state.claude_auth = FakeAuth()
    yield client
    delattr(client.app.state, "claude_auth")


def test_claude_auth_status(auth_client):
    fake: FakeAuth = auth_client.app.state.claude_auth
    res = auth_client.get("/chat/claude-auth/status")
    assert res.status_code == 200
    body = res.json()
    assert body["connected"] is True
    # 토큰 값 미노출 — boolean만
    assert "token" not in body
    # 이슈 12 A — 싼 조회는 실호출을 하지 않는다 + 계정 식별을 준다
    assert fake.verified == 0
    assert body["verified"] is None
    assert body["account"]["email"] == "me@example.com"
    assert body["console_supported"] is True


def test_claude_auth_verify_is_separate_action(auth_client):
    """비싼 실호출 검증은 별도 엔드포인트 — 기본 상태 조회를 느리게 만들지 않는다."""
    fake: FakeAuth = auth_client.app.state.claude_auth
    res = auth_client.post("/chat/claude-auth/verify")
    assert res.status_code == 200
    assert fake.verified == 1
    assert res.json()["verified"] is True
    assert "token" not in res.json()



def test_claude_auth_open_login_501_when_console_unsupported(auth_client):
    """콘솔 창은 보조 수단 — 미지원이면 501, 웹 복구 흐름은 그대로 산다."""
    auth_client.app.state.claude_auth.console_supported = False
    res = auth_client.post("/chat/claude-auth/open-login", json={"mode": "setup-token"})
    assert res.status_code == 501


def test_claude_auth_token_save_and_delete(auth_client):
    fake: FakeAuth = auth_client.app.state.claude_auth
    res = auth_client.post("/chat/claude-auth/token", json={"token": "sk-ant-oat01-x"})
    assert res.status_code == 200 and fake.saved == ["sk-ant-oat01-x"]
    assert res.json()["token_saved"] is True  # 저장 후 상태 동반 반환
    assert auth_client.delete("/chat/claude-auth/token").status_code == 200
    assert fake.cleared == 1


def test_claude_auth_token_invalid_returns_422(auth_client):
    res = auth_client.post("/chat/claude-auth/token", json={"token": "has space"})
    assert res.status_code == 422


def test_claude_auth_open_login(auth_client):
    fake: FakeAuth = auth_client.app.state.claude_auth
    assert auth_client.post(
        "/chat/claude-auth/open-login", json={"mode": "setup-token"}
    ).status_code == 200
    assert fake.opened == ["setup-token"]
    assert auth_client.post(
        "/chat/claude-auth/open-login", json={"mode": "evil"}
    ).status_code == 422


def test_restore_snapshot_supports_draft(client):
    """AI의 draft 수정 되돌리기 — ("draft","draft") 허용 (이슈 02)."""
    store: WorkspaceStore = _stores(client.app).workspaces
    snaps: WorkspaceSnapshotStore = _stores(client.app).snapshots
    spec_a = PipelineSpec.model_validate(
        {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []})
    store.put("draft", "draft", spec=spec_a)
    snaps.save(store.get("draft", "draft"))
    store.put("draft", "draft", spec=PipelineSpec.model_validate(
        {"nodes": [{"id": "b", "type": "t", "params": {}}], "edges": []}))
    res = client.post("/chat/restore-snapshot", json={"namespace": "draft", "name": "draft"})
    assert res.status_code == 200
    assert store.get("draft", "draft").spec.nodes[0].id == "a"


def test_restore_snapshot_draft_requires_fixed_name(client):
    res = client.post("/chat/restore-snapshot", json={"namespace": "draft", "name": "x"})
    assert res.status_code == 422


# I-1: restore-snapshot namespace/name 검증 (path-traversal 가드)
def test_restore_snapshot_invalid_namespace_returns_422(client):
    res = client.post("/chat/restore-snapshot", json={"namespace": "etc", "name": "x"})
    assert res.status_code == 422


def test_restore_snapshot_invalid_name_returns_422(client):
    res = client.post("/chat/restore-snapshot", json={"namespace": "user", "name": "../evil"})
    assert res.status_code == 422


# I-2 + M-1: 미배선 가드 — chat_manager 없으면 503 / WS 1013
# lifespan이 이제 chat_manager를 배선하므로, chat_router만 탑재한
# 미니 앱(lifespan 없음)으로 미배선 경로를 검증한다.
def test_unwired_guard_returns_503_and_ws_1013(tmp_path):
    from swing_trader.api.chat import router as chat_r

    mini, stores = scoped_app(chat_r, root=tmp_path)
    stores.chat_manager = None  # 어댑터 미배선(SDK 미설치 등)을 흉내
    with TestClient(mini) as c:
        assert c.get("/chat/history").status_code == 503
        assert c.post("/chat/reset").status_code == 503
        with pytest.raises(WebSocketDisconnect) as exc:
            with c.websocket_connect("/ws/chat"):
                pass
        assert exc.value.code == 1013


# M-2-1: error 후 같은 연결 재시도
class ErrorThenOkAdapter:
    """첫 send는 raise, 두 번째는 정상 yield."""

    def __init__(self):
        self._call = 0

    async def send(self, text, *, workspace, conversation):
        self._call += 1
        if self._call == 1:
            raise RuntimeError("fake error")
        yield ChatEvent(type="assistant_text", text="ok")
        yield ChatEvent(type="done")

    async def reset(self, workspace, conversation=None): ...


def test_ws_error_then_retry_same_connection(tmp_path):
    manager = ChatSessionManager(ErrorThenOkAdapter(), log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        _stores(c.app).chat_manager = manager
        try:
            with c.websocket_connect("/ws/chat") as ws:
                # 첫 턴 — error 이벤트 수신
                ws.send_json({"text": "첫 턴"})
                ev = ws.receive_json()
                assert ev["type"] == "error"

                # 같은 연결에서 두 번째 턴 — done까지 정상 진행
                ws.send_json({"text": "두 번째 턴"})
                events = []
                while True:
                    e = ws.receive_json()
                    events.append(e["type"])
                    if e["type"] in ("done", "error"):
                        break
                assert events[-1] == "done"
        finally:
            _stores(c.app).chat_manager = None


# M-2-2: 스트림 중 끊김 → 재연결 (lock 회귀 가드)
class MultiEventAdapter:
    async def send(self, text, *, workspace, conversation):
        yield ChatEvent(type="assistant_text", text="chunk1")
        yield ChatEvent(type="assistant_text", text="chunk2")
        yield ChatEvent(type="done")

    async def reset(self, workspace, conversation=None): ...


def test_ws_disconnect_and_reconnect(tmp_path):
    manager = ChatSessionManager(MultiEventAdapter(), log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        _stores(c.app).chat_manager = manager
        try:
            # 첫 연결 — 이벤트 1개만 받고 with 블록 탈출(끊김)
            with c.websocket_connect("/ws/chat") as ws:
                ws.send_json({"text": "hi"})
                ws.receive_json()  # chunk1만 받고 연결 종료

            # 재연결 — 새 send가 done까지 정상 완료 (lock 풀렸는지 검증)
            with c.websocket_connect("/ws/chat") as ws:
                ws.send_json({"text": "재연결"})
                events = []
                while True:
                    e = ws.receive_json()
                    events.append(e["type"])
                    if e["type"] in ("done", "error"):
                        break
                assert events[-1] == "done"
        finally:
            _stores(c.app).chat_manager = None


# ── 인증 실패 기억이 상태 라우트까지 흐르는가 (감사 우려 2, 실경로 배선) ────
#
# 두 컴포넌트가 **같은 기억**을 보는지가 이 기능의 전부다: 턴이 401을 겪고
# (ChatSessionManager), 다음 진입의 게이트가 그걸 읽는다(/chat/claude-auth/status).
# 어느 한쪽만 고치면 프론트는 여전히 열린 채로 401 왕복을 반복한다.

def test_status_route_reports_failure_recorded_by_a_chat_turn(client, tmp_path):
    from swing_trader.chat.auth import ClaudeAuthService

    class Expired:
        """만료 자격의 어댑터 — 라이브 실측과 같은 401 예외를 던진다."""

        async def send(self, text, *, workspace, conversation):
            raise RuntimeError("API Error: 401 Invalid bearer token")
            yield  # pragma: no cover — 제너레이터 성립용

        async def reset(self, workspace, conversation=None): ...

    # 실 서비스(주입 runner만 fake) — 기억은 주입하지 않는다 = 프로세스 전역 1벌
    def runner(cmd, timeout):
        return 0, json.dumps({"loggedIn": True, "email": "me@example.com"})

    client.app.state.claude_auth = ClaudeAuthService(tmp_path, runner=runner)
    try:
        before = client.get("/chat/claude-auth/status").json()
        assert before["logged_in"] is True and before["auth_failed"] is False

        mgr = ChatSessionManager(Expired(), log_dir=tmp_path / "chat")
        async def drain():
            return [e async for e in mgr.send("hi")]

        asyncio.run(drain())

        after = client.get("/chat/claude-auth/status").json()
        assert after["logged_in"] is True      # CLI는 여전히 "로그인됨"이라 한다
        assert after["auth_failed"] is True    # 실제 호출은 실패했다 — 게이트가 닫힌다
    finally:
        delattr(client.app.state, "claude_auth")
