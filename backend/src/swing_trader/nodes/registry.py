from __future__ import annotations

from .base import Node

_REGISTRY: dict[str, type[Node]] = {}


def register_node(cls: type[Node]) -> type[Node]:
    """클래스 데코레이터. 모듈 import 시점에 글로벌 레지스트리에 등록."""
    type_name = getattr(cls, "type_name", None)
    if not type_name:
        raise ValueError(f"{cls.__name__}.type_name must be a non-empty string")
    if type_name in _REGISTRY:
        raise ValueError(
            f"Duplicate node type_name: {type_name} "
            f"(already registered as {_REGISTRY[type_name].__name__})"
        )
    _REGISTRY[type_name] = cls
    return cls


def get_node_class(type_name: str) -> type[Node]:
    if type_name not in _REGISTRY:
        raise KeyError(f"Unknown node type: {type_name}")
    return _REGISTRY[type_name]


def list_nodes() -> list[dict]:
    """라이브러리 메타 정보 + 각 노드의 파라미터 JSON Schema."""
    return [
        {
            "type": cls.type_name,
            "category": cls.category.value,
            "display_name": cls.display_name,
            "params_schema": cls.Params.model_json_schema(),
        }
        for cls in _REGISTRY.values()
    ]


def clear_registry() -> None:
    """테스트 전용. 프로덕션 코드에서 호출하지 말 것."""
    _REGISTRY.clear()
