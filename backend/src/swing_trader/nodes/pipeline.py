from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class NodeSpec(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class EdgeSpec(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class PipelineSpec(BaseModel):
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]


class PipelineResult(BaseModel):
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]


class Pipeline:
    """다음 Task에서 검증·실행 로직 추가."""

    def __init__(self, spec: PipelineSpec):
        self.spec = spec
