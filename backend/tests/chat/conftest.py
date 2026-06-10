"""chat 도구 테스트 공용 픽스처 — 노드 레지스트리 + 실제 스토어 조립."""
import pytest

from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.nodes.library import register_all_nodes
from swing_trader.nodes.registry import clear_registry
from swing_trader.run_history import RunHistory
from swing_trader.workspaces import WorkspaceStore


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    register_all_nodes()
    yield
    clear_registry()


@pytest.fixture
def svc(tmp_path):
    actions: list[dict] = []
    service = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        on_action=actions.append,
    )
    service._test_actions = actions  # 테스트 관찰용
    return service
