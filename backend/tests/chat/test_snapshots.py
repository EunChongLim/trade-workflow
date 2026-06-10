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
    _put(ws, SPEC_A)
    snaps.save(ws.get("user", "w1"))
    _put(ws, SPEC_B)
    snaps.save(ws.get("user", "w1"))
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


def test_restore_skips_corrupt_and_uses_previous(tmp_path):
    """손상된 최신 스냅샷은 unlink하고 그 이전 유효 스냅샷으로 복원한다."""
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=20)
    _put(ws, SPEC_A)
    good_path = snaps.save(ws.get("user", "w1"))   # SPEC_A 백업 (유효)
    _put(ws, SPEC_B)
    bad_path = snaps.save(ws.get("user", "w1"))    # SPEC_B 백업 → 곧 손상시킴
    # 최신 파일을 깨진 JSON으로 덮어써서 손상 시뮬레이션
    bad_path.write_bytes(b"{broken json")
    # restore는 손상 파일을 건너뛰고 이전 유효 파일(SPEC_A)로 복원해야 한다
    assert snaps.restore("user", "w1", ws) is True
    assert ws.get("user", "w1").spec.nodes[0].id == "a"
    # 손상 파일은 삭제됐어야 한다
    assert not bad_path.exists()
    # 유효했던 파일도 pop됐다
    assert not good_path.exists()
    # 이제 스냅샷이 없으므로 False
    assert snaps.restore("user", "w1", ws) is False
