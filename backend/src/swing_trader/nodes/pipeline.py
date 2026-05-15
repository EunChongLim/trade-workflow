from __future__ import annotations

from collections import defaultdict, deque
from datetime import date
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from .base import ExecutionContext, MetaNode
from .errors import NodeContractError, NodeExecutionError, PipelineValidationError
from .registry import get_node_class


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
    reference_time: date | None = None
    """Live 모드는 ``None``(``date.today()``로 해석). Backtest 모드 외에도 클라이언트가
    명시적 시점 분석을 원할 때 사용 가능."""


class PipelineResult(BaseModel):
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]


class Pipeline:
    def __init__(self, spec: PipelineSpec):
        self.spec = spec
        self._adjacency: dict[str, list[str]] = defaultdict(list)
        self._reverse_adjacency: dict[str, list[str]] = defaultdict(list)
        self._instances: dict = {}  # node_id -> Node instance
        self._topological_order: list[str] = []
        self._validate()

    def _validate(self) -> None:
        node_ids_list = [n.id for n in self.spec.nodes]
        node_ids = set(node_ids_list)

        if len(node_ids) != len(node_ids_list):
            raise PipelineValidationError("Duplicate node id")

        for edge in self.spec.edges:
            if edge.source not in node_ids:
                raise PipelineValidationError(f"Edge source not found: {edge.source}")
            if edge.target not in node_ids:
                raise PipelineValidationError(f"Edge target not found: {edge.target}")

        for edge in self.spec.edges:
            self._adjacency[edge.source].append(edge.target)
            self._reverse_adjacency[edge.target].append(edge.source)

        for node_spec in self.spec.nodes:
            try:
                cls = get_node_class(node_spec.type)
            except KeyError as e:
                raise PipelineValidationError(f"Unknown node type: {node_spec.type}") from e
            try:
                params = cls.Params(**node_spec.params)
            except Exception as e:
                raise PipelineValidationError(
                    f"Invalid params for node {node_spec.id} ({node_spec.type}): {e}"
                ) from e
            incoming_count = len(self._reverse_adjacency[node_spec.id])
            if incoming_count < cls.min_inputs:
                raise PipelineValidationError(
                    f"Node {node_spec.id} ({node_spec.type}) needs at least "
                    f"{cls.min_inputs} inputs, got {incoming_count}"
                )
            if cls.max_inputs is not None and incoming_count > cls.max_inputs:
                raise PipelineValidationError(
                    f"Node {node_spec.id} ({node_spec.type}) accepts at most "
                    f"{cls.max_inputs} inputs, got {incoming_count}"
                )
            self._instances[node_spec.id] = cls(params)

        self._topological_order = self._topological_sort(node_ids)

    def _topological_sort(self, node_ids: set[str]) -> list[str]:
        in_degree = {nid: len(self._reverse_adjacency[nid]) for nid in node_ids}
        queue = deque(sorted([nid for nid, deg in in_degree.items() if deg == 0]))
        order: list[str] = []
        while queue:
            nid = queue.popleft()
            order.append(nid)
            for next_id in sorted(self._adjacency[nid]):
                in_degree[next_id] -= 1
                if in_degree[next_id] == 0:
                    queue.append(next_id)
        if len(order) != len(node_ids):
            raise PipelineValidationError("Cycle detected in pipeline graph")
        return order

    def run(self, context: ExecutionContext | None = None) -> PipelineResult:
        if context is None:
            context = ExecutionContext()
        results: dict[str, pd.DataFrame] = {}

        for nid in self._topological_order:
            node = self._instances[nid]

            try:
                if isinstance(node, MetaNode):
                    # 메타 노드: input edges로 이어진 ancestor 그래프를 sub_spec으로 묶어
                    # SubPipelineRunner를 전달. inputs는 사용 안 함 — 메타 노드가 시점별 재실행.
                    sub_spec = self._extract_sub_spec(nid)
                    sub_runner = SubPipelineRunner(sub_spec, context)
                    df_out = node.run_meta(sub_runner, context)
                else:
                    incoming = self._reverse_adjacency[nid]
                    inputs = [results[src_id] for src_id in incoming]
                    df_out = node.run(inputs, context)
            except NodeContractError as e:
                # 베이스는 node_id를 모름. Pipeline에서 보강한 새 인스턴스로 re-raise.
                raise NodeContractError(
                    type_name=e.type_name,
                    message=e.message,
                    node_id=nid,
                ) from e
            except Exception as e:
                raise NodeExecutionError(
                    node_id=nid,
                    node_type=node.type_name,
                    cause=e,
                ) from e

            results[nid] = df_out

        terminal_ids = [nid for nid in self._topological_order if not self._adjacency[nid]]
        return PipelineResult(
            node_results={nid: df.to_dict(orient="records") for nid, df in results.items()},
            terminal_node_ids=terminal_ids,
        )

    def _extract_sub_spec(self, meta_node_id: str) -> PipelineSpec:
        """``meta_node_id``의 모든 ancestor 노드 + 그들 사이 edge로 구성된 sub-PipelineSpec."""
        ancestors: set[str] = set()
        stack = list(self._reverse_adjacency[meta_node_id])
        while stack:
            nid = stack.pop()
            if nid in ancestors:
                continue
            ancestors.add(nid)
            stack.extend(self._reverse_adjacency[nid])

        sub_nodes = [n for n in self.spec.nodes if n.id in ancestors]
        sub_edges = [
            e
            for e in self.spec.edges
            if e.source in ancestors and e.target in ancestors
        ]
        return PipelineSpec(nodes=sub_nodes, edges=sub_edges)


class SubPipelineRunner:
    """메타 노드에 전달되는 sub-pipeline 재실행기.

    메타 노드가 ``run_at(reference_time)``을 호출하면 sub-pipeline 전체가 그 시점으로 실행되어
    ``PipelineResult``를 반환. 같은 ``base_context.data_source`` 인스턴스를 공유하여 인메모리/
    디스크 캐시가 시점 간 hit 가능.
    """

    def __init__(self, sub_spec: PipelineSpec, base_context: ExecutionContext) -> None:
        self._sub_spec = sub_spec
        self._base_context = base_context

    def run_at(self, reference_time: date) -> PipelineResult:
        ctx = ExecutionContext(
            data_source=self._base_context.data_source,
            reference_time=reference_time,
        )
        return Pipeline(self._sub_spec).run(ctx)
