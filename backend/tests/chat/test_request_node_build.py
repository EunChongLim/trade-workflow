"""request_node_build 도구 — 승인 카드 생성까지만, 실행은 사용자 몫 (스펙 §3.1)."""

import pytest

from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.nodebuild.registry import NodeBuildRegistry
from swing_trader.run_history import RunHistory
from swing_trader.workspaces import WorkspaceStore


@pytest.fixture
def actions() -> list[dict]:
    return []


@pytest.fixture
def node_builds(tmp_path) -> NodeBuildRegistry:
    return NodeBuildRegistry(history_path=tmp_path / "builds.jsonl")


@pytest.fixture
def svc_with_builds(tmp_path, actions, node_builds) -> ChatToolService:
    return ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        on_action=actions.append,
        node_builds=node_builds,
    )


def test_request_creates_pending_and_emits_action(svc_with_builds, node_builds, actions):
    out = svc_with_builds.request_node_build("뉴스 노드", "## 요구사항\n...")
    assert out["ok"] is True
    assert out["status"] == "pending_approval"
    assert "승인" in out["hint"]  # AI에게 "기다려라"를 계약으로 알린다
    snap = node_builds.snapshot()
    assert snap["build_id"] == out["build_id"]
    assert snap["status"] == "pending_approval"
    assert actions[-1]["kind"] == "node_build_requested"
    assert actions[-1]["build_id"] == out["build_id"]
    assert actions[-1]["title"] == "뉴스 노드"


def test_request_without_wiring_rejected(svc):
    with pytest.raises(ValueError, match="배선"):
        svc.request_node_build("t", "b")


def test_request_empty_title_rejected(svc_with_builds):
    with pytest.raises(ValueError):
        svc_with_builds.request_node_build("  ", "b")


def test_request_while_slot_occupied_rejected(svc_with_builds):
    svc_with_builds.request_node_build("a", "b")
    with pytest.raises(ValueError, match="진행 중"):
        svc_with_builds.request_node_build("c", "d")
