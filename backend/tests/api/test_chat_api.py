"""AI 패널 API — history/reset/restore-snapshot + WS 채팅 (fake 어댑터)."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.main import app
from swing_trader.nodes.pipeline import PipelineSpec
from swing_trader.workspaces import WorkspaceStore


class FakeAdapter:
    async def send(self, text, *, workspace):
        yield ChatEvent(type="assistant_text", text=f"echo:{text}")
        yield ChatEvent(type="action", action={"kind": "issue_created", "path": "x", "title": "t"})
        yield ChatEvent(type="done")

    async def reset(self, workspace): ...


@pytest.fixture
def client(tmp_path):
    with TestClient(app) as c:
        # lifespan이 state를 세팅한 뒤 테스트 격리용으로 덮어쓴다
        c.app.state.chat_manager = ChatSessionManager(FakeAdapter(), log_dir=tmp_path / "chat")
        c.app.state.workspaces = WorkspaceStore(tmp_path / "ws")
        c.app.state.snapshots = WorkspaceSnapshotStore(tmp_path / "snap")
        yield c
        # chat_manager는 lifespan이 세팅하지 않는 키 — 누수 방지를 위해 명시 제거
        if hasattr(c.app.state, "chat_manager"):
            delattr(c.app.state, "chat_manager")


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
        ws.send_json({"text": "hi"})
        while ws.receive_json()["type"] != "done":
            pass
    hist = client.get("/chat/history").json()
    assert len(hist) == 2
    client.post("/chat/reset")
    assert client.get("/chat/history").json() == []


def test_restore_snapshot_endpoint(client):
    store: WorkspaceStore = client.app.state.workspaces
    snaps: WorkspaceSnapshotStore = client.app.state.snapshots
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
def test_unwired_guard_returns_503_and_ws_1013():
    from fastapi import FastAPI
    from swing_trader.api.chat import router as chat_r

    mini = FastAPI()
    mini.include_router(chat_r)
    # chat_manager 미배선 상태 그대로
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

    async def send(self, text, *, workspace):
        self._call += 1
        if self._call == 1:
            raise RuntimeError("fake error")
        yield ChatEvent(type="assistant_text", text="ok")
        yield ChatEvent(type="done")

    async def reset(self, workspace): ...


def test_ws_error_then_retry_same_connection(tmp_path):
    manager = ChatSessionManager(ErrorThenOkAdapter(), log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        c.app.state.chat_manager = manager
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
            if hasattr(app.state, "chat_manager"):
                delattr(app.state, "chat_manager")


# M-2-2: 스트림 중 끊김 → 재연결 (lock 회귀 가드)
class MultiEventAdapter:
    async def send(self, text, *, workspace):
        yield ChatEvent(type="assistant_text", text="chunk1")
        yield ChatEvent(type="assistant_text", text="chunk2")
        yield ChatEvent(type="done")

    async def reset(self, workspace): ...


def test_ws_disconnect_and_reconnect(tmp_path):
    manager = ChatSessionManager(MultiEventAdapter(), log_dir=tmp_path / "chat")
    with TestClient(app) as c:
        c.app.state.chat_manager = manager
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
            if hasattr(app.state, "chat_manager"):
                delattr(app.state, "chat_manager")
