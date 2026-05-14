"""swing-trader 노드 라이브러리 — MVP 0의 3개 노드부터 점진적 확장."""

from ..registry import register_node
from .filters import BoxBreakoutFilterNode
from .outputs import ResultListOutputNode
from .sources import KOSPI200SourceNode

ALL_LIBRARY_NODES = [
    KOSPI200SourceNode,
    BoxBreakoutFilterNode,
    ResultListOutputNode,
]


def register_all_nodes() -> None:
    """모든 라이브러리 노드를 글로벌 레지스트리에 등록.

    FastAPI 시동 시 한 번 호출. 테스트는 매 테스트마다 clear_registry 후
    필요하면 다시 호출한다 (conftest.py의 fixture가 격리 보장).
    """
    for cls in ALL_LIBRARY_NODES:
        register_node(cls)


__all__ = [
    "ALL_LIBRARY_NODES",
    "BoxBreakoutFilterNode",
    "KOSPI200SourceNode",
    "ResultListOutputNode",
    "register_all_nodes",
]
