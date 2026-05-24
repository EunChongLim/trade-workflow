"""WorkspaceStore — Claude–Canvas 협업 워크스페이스 저장소 (ADR 0007)."""

from __future__ import annotations

from datetime import datetime, timezone

from swing_trader.nodes import PipelineSpec
from swing_trader.workspaces import WorkspaceMeta, WorkspaceStore


def test_put_then_get_round_trips_workspace(tmp_path):
    """첫 tracer bullet — PUT한 PipelineSpec을 같은 (namespace, name)으로 GET하면
    동일 spec + 정체성(namespace/name)이 돌아온다. ADR 0007 결정 1번(워크스페이스 =
    PipelineSpec + 메타)의 가장 좁은 verifying behavior.
    """
    store = WorkspaceStore(tmp_path / "workspaces")
    spec = PipelineSpec(nodes=[], edges=[])

    saved = store.put("claude", "h1", spec=spec)

    assert saved.namespace == "claude"
    assert saved.name == "h1"
    assert saved.spec == spec

    loaded = store.get("claude", "h1")

    assert loaded is not None
    assert loaded.namespace == "claude"
    assert loaded.name == "h1"
    assert loaded.spec == spec


def test_re_put_updates_updated_at_keeps_created_at(tmp_path):
    """두 번째 PUT은 ``updated_at``만 갱신하고 ``created_at``은 유지한다.
    ADR 0007 결정 1번 — created_at/updated_at 자동 부여 + PUT마다 updated_at 갱신.
    """
    t1 = datetime(2026, 5, 23, 10, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 5, 24, 14, 30, 0, tzinfo=timezone.utc)
    times = iter([t1, t2])
    store = WorkspaceStore(tmp_path / "workspaces", now_fn=lambda: next(times))
    spec = PipelineSpec(nodes=[], edges=[])

    first = store.put("claude", "h1", spec=spec)
    second = store.put("claude", "h1", spec=spec, label="updated")

    assert first.created_at == t1
    assert first.updated_at == t1
    assert second.created_at == t1  # 유지
    assert second.updated_at == t2  # 갱신
    assert second.label == "updated"


def test_get_missing_returns_none(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    assert store.get("claude", "nonexistent") is None


def test_delete_existing_then_get_returns_none(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    store.put("claude", "h1", spec=PipelineSpec(nodes=[], edges=[]))

    assert store.delete("claude", "h1") is True
    assert store.get("claude", "h1") is None


def test_delete_missing_returns_false(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    assert store.delete("claude", "nonexistent") is False


def test_list_returns_meta_only_filtered_by_namespace(tmp_path):
    """LIST는 ``WorkspaceMeta``(spec 미포함)를 namespace 필터로 반환한다.
    ADR 0007 결정 2번 — LIST 응답에서 spec 페이로드 제외(드롭다운 표시 충분).
    """
    store = WorkspaceStore(tmp_path / "workspaces")
    spec = PipelineSpec(nodes=[], edges=[])
    store.put("claude", "h1", spec=spec, label="hypothesis 1")
    store.put("claude", "h2", spec=spec)
    store.put("user", "draft", spec=spec)

    claude_entries = store.list("claude")
    user_entries = store.list("user")

    assert {e.name for e in claude_entries} == {"h1", "h2"}
    assert {e.name for e in user_entries} == {"draft"}
    # WorkspaceMeta 타입 + spec 필드 부재
    h1 = next(e for e in claude_entries if e.name == "h1")
    assert isinstance(h1, WorkspaceMeta)
    assert h1.label == "hypothesis 1"
    assert not hasattr(h1, "spec")


def test_list_empty_namespace_returns_empty(tmp_path):
    store = WorkspaceStore(tmp_path / "workspaces")
    assert store.list("claude") == []


def test_persists_across_store_instances(tmp_path):
    """디스크 영속 — 새 ``WorkspaceStore`` 인스턴스가 디스크에서 복원한다.
    백엔드 재시작 시나리오 회귀 보호.
    """
    root = tmp_path / "workspaces"
    spec = PipelineSpec(nodes=[], edges=[])

    s1 = WorkspaceStore(root)
    s1.put("claude", "h1", spec=spec, label="persisted")

    # 새 인스턴스
    s2 = WorkspaceStore(root)

    ws = s2.get("claude", "h1")
    assert ws is not None
    assert ws.label == "persisted"
    assert ws.spec == spec

    metas = s2.list("claude")
    assert [m.name for m in metas] == ["h1"]


def test_list_skips_corrupted_json_file(tmp_path):
    """손상된 JSON 파일은 LIST에서 *해당 파일만* 제외, 다른 워크스페이스는 정상.
    SettingsStore의 손상 회복 패턴 — 한 파일 손상이 다른 파일로 번지지 않는다.
    """
    root = tmp_path / "workspaces"
    spec = PipelineSpec(nodes=[], edges=[])

    store = WorkspaceStore(root)
    store.put("claude", "h1", spec=spec)
    store.put("claude", "h2", spec=spec)

    # 디스크에 직접 손상된 JSON 파일 주입
    (root / "claude" / "broken.json").write_text("not valid json {", encoding="utf-8")

    metas = store.list("claude")
    assert {m.name for m in metas} == {"h1", "h2"}
    # 단일 GET도 손상 파일에 대해 None 반환 (다른 워크스페이스 영향 없음)
    assert store.get("claude", "broken") is None
    assert store.get("claude", "h1") is not None


def test_put_and_delete_publish_to_broker_when_provided(tmp_path):
    """ADR 0007 결정 5번 — Store가 broker 옵션을 받으면 put/delete 후 publish."""
    import asyncio

    from swing_trader.workspaces import WorkspaceBroker

    async def run() -> None:
        broker = WorkspaceBroker()
        store = WorkspaceStore(tmp_path / "workspaces", broker=broker)
        q = broker.subscribe("claude")

        store.put("claude", "h1", spec=PipelineSpec(nodes=[], edges=[]))
        upserted = await asyncio.wait_for(q.get(), timeout=1.0)
        assert upserted.type == "workspace_upserted"
        assert upserted.namespace == "claude"
        assert upserted.name == "h1"

        store.delete("claude", "h1")
        deleted = await asyncio.wait_for(q.get(), timeout=1.0)
        assert deleted.type == "workspace_deleted"

    asyncio.run(run())


def test_no_broker_means_no_publish_calls(tmp_path):
    """broker=None 시 put/delete가 publish 호출 없이 정상 동작."""
    store = WorkspaceStore(tmp_path / "workspaces")  # broker 옵션 없음
    store.put("claude", "h1", spec=PipelineSpec(nodes=[], edges=[]))
    assert store.delete("claude", "h1") is True
