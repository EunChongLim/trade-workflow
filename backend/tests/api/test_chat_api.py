"""AI 패널 API — history/reset/restore-snapshot + WS 채팅 (fake 어댑터)."""
import pytest
from fastapi.testclient import TestClient

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.main import app
from swing_trader.nodes.pipeline import PipelineSpec
from swing_trader.workspaces import WorkspaceStore


class FakeAdapter:
    async def send(self, text):
        yield ChatEvent(type="assistant_text", text=f"echo:{text}")
        yield ChatEvent(type="action", action={"kind": "issue_created", "path": "x", "title": "t"})
        yield ChatEvent(type="done")

    async def reset(self): ...


@pytest.fixture
def client(tmp_path):
    with TestClient(app) as c:
        # lifespan이 state를 세팅한 뒤 테스트 격리용으로 덮어쓴다
        c.app.state.chat_manager = ChatSessionManager(FakeAdapter(), log_dir=tmp_path / "chat")
        c.app.state.workspaces = WorkspaceStore(tmp_path / "ws")
        c.app.state.snapshots = WorkspaceSnapshotStore(tmp_path / "snap")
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
