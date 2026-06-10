"""WorkspaceSnapshotStore — AI 쓰기 전 자동 백업 + 되돌리기 (ADR 0010)."""
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.workspaces import WorkspaceStore
from swing_trader.nodes.pipeline import PipelineSpec

SPEC_A = {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []}
SPEC_B = {"nodes": [{"id": "b", "type": "t", "params": {}}], "edges": []}


def _put(store: WorkspaceStore, spec_dict):
    return store.put("user", "w1", spec=PipelineSpec.model_validate(spec_dict))


def test_save_and_restore_roundtrip(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=20)
    _put(ws, SPEC_A)
    snaps.save(ws.get("user", "w1"))          # AI 쓰기 직전 백업
    _put(ws, SPEC_B)                           # AI가 덮어씀
    assert ws.get("user", "w1").spec.nodes[0].id == "b"
    assert snaps.restore("user", "w1", ws) is True   # 되돌리기
    assert ws.get("user", "w1").spec.nodes[0].id == "a"


def test_restore_pops_latest_so_repeat_undoes_further(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=20)
    _put(ws, SPEC_A); snaps.save(ws.get("user", "w1"))
    _put(ws, SPEC_B); snaps.save(ws.get("user", "w1"))
    _put(ws, {"nodes": [{"id": "c", "type": "t", "params": {}}], "edges": []})
    snaps.restore("user", "w1", ws)
    assert ws.get("user", "w1").spec.nodes[0].id == "b"
    snaps.restore("user", "w1", ws)            # 한 번 더 = 한 단계 더 과거로
    assert ws.get("user", "w1").spec.nodes[0].id == "a"
    assert snaps.restore("user", "w1", ws) is False  # 더 없음


def test_keep_limit_prunes_oldest(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=3)
    for i in range(5):
        _put(ws, {"nodes": [{"id": f"n{i}", "type": "t", "params": {}}], "edges": []})
        snaps.save(ws.get("user", "w1"))
    assert snaps.count("user", "w1") == 3


def test_restore_missing_returns_false(tmp_path):
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots")
    assert snaps.restore("user", "nope", ws) is False
