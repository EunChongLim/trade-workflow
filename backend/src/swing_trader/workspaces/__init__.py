"""Claude–Canvas 워크스페이스 동기화 (ADR 0007).

워크스페이스 = PipelineSpec + 메타. 네임스페이스(`user/` vs `claude/`)로
단방향 협업 채널 의미 강제.
"""

from .broker import WorkspaceBroker, WorkspaceEvent
from .store import (
    ALLOWED_NAMESPACES,
    RESERVED_NAMES,
    Workspace,
    WorkspaceMeta,
    WorkspaceStore,
    is_reserved_name,
)

__all__ = [
    "ALLOWED_NAMESPACES",
    "RESERVED_NAMES",
    "Workspace",
    "WorkspaceBroker",
    "WorkspaceEvent",
    "WorkspaceMeta",
    "WorkspaceStore",
    "is_reserved_name",
]
