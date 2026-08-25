from __future__ import annotations

import inspect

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


def _own_docstring(cls: type[Node]) -> str:
    """클래스 *자체*의 docstring만 정리해 반환 (MRO 미상속).

    ``inspect.getdoc``은 docstring이 없으면 부모로 거슬러 올라가 카테고리 베이스의
    일반 설명을 돌려준다. 노드별 역할 설명이 목적이므로 자체 ``__doc__``만 쓴다 —
    없으면 빈 문자열.
    """
    doc = cls.__dict__.get("__doc__")
    return inspect.cleandoc(doc) if doc else ""


def list_nodes() -> list[dict]:
    """라이브러리 메타 정보 + 각 노드의 파라미터 JSON Schema."""
    return [
        {
            "type": cls.type_name,
            "category": cls.category.value,
            "display_name": cls.display_name,
            "description": _own_docstring(cls),
            "params_schema": cls.Params.model_json_schema(),
            # 지원 봉 단위 (ADR 0013) — AI 패널·캔버스가 "이 노드는 일봉
            # 전용"을 카탈로그에서 바로 읽는다.
            "timeframes": sorted(cls.supported_timeframes),
        }
        for cls in _REGISTRY.values()
    ]


def clear_registry() -> None:
    """테스트 전용. 프로덕션 코드에서 호출하지 말 것."""
    _REGISTRY.clear()
