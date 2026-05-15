import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import type { PipelineSpec } from "./types";

export function buildPipelineSpec(nodes: Node[], edges: Edge[]): PipelineSpec {
  return {
    nodes: nodes.map((n) => {
      const data = n.data as CanvasNodeData;
      return {
        id: n.id,
        type: data.type,
        params: data.params,
      };
    }),
    edges: edges.map((e) => ({
      source: e.source,
      target: e.target,
    })),
  };
}

/** 메타 노드와 그 후손 nodeId 집합 — 자동 미리보기에서 제외. */
export function findMetaNodesAndDescendants(
  nodes: Node[],
  edges: Edge[],
): Set<string> {
  const metaIds = new Set(
    nodes
      .filter((n) => (n.data as CanvasNodeData).category === "meta")
      .map((n) => n.id),
  );
  if (metaIds.size === 0) return metaIds;

  const adjacency = new Map<string, string[]>();
  for (const e of edges) {
    if (!adjacency.has(e.source)) adjacency.set(e.source, []);
    adjacency.get(e.source)!.push(e.target);
  }
  const excluded = new Set(metaIds);
  const stack = [...metaIds];
  while (stack.length > 0) {
    const cur = stack.pop()!;
    for (const next of adjacency.get(cur) ?? []) {
      if (!excluded.has(next)) {
        excluded.add(next);
        stack.push(next);
      }
    }
  }
  return excluded;
}

/** 메타 노드 + 후손을 제거한 PipelineSpec — 자동 미리보기 전용. */
export function buildPreviewPipelineSpec(
  nodes: Node[],
  edges: Edge[],
): PipelineSpec {
  const excluded = findMetaNodesAndDescendants(nodes, edges);
  const filteredNodes = nodes.filter((n) => !excluded.has(n.id));
  const filteredEdges = edges.filter(
    (e) => !excluded.has(e.source) && !excluded.has(e.target),
  );
  return buildPipelineSpec(filteredNodes, filteredEdges);
}
