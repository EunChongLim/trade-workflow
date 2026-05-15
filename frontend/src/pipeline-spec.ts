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

/** 자동 미리보기에서 제외할 노드 nodeId 집합.
 *
 * 메타 노드(Backtest): 무거운 시뮬레이션 — 명시적 실행.
 * Output 노드(캔들 차트/엑셀 다운로드 등): 외부 효과 또는 무거운 enrichment(OHLCV
 * fetch) 가능 — 명시적 실행. 노드 선택 시 미리보기는 그 직전 일반 노드의 결과로
 * 충분.
 */
export function findAutoPreviewExclusions(
  nodes: Node[],
  edges: Edge[],
): Set<string> {
  const heavyIds = new Set(
    nodes
      .filter((n) => {
        const cat = (n.data as CanvasNodeData).category;
        return cat === "meta" || cat === "output";
      })
      .map((n) => n.id),
  );
  if (heavyIds.size === 0) return heavyIds;

  const adjacency = new Map<string, string[]>();
  for (const e of edges) {
    if (!adjacency.has(e.source)) adjacency.set(e.source, []);
    adjacency.get(e.source)!.push(e.target);
  }
  const excluded = new Set(heavyIds);
  const stack = [...heavyIds];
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

/** 메타/Output 노드 + 후손을 제거한 PipelineSpec — 자동 미리보기 전용. */
export function buildPreviewPipelineSpec(
  nodes: Node[],
  edges: Edge[],
): PipelineSpec {
  const excluded = findAutoPreviewExclusions(nodes, edges);
  const filteredNodes = nodes.filter((n) => !excluded.has(n.id));
  const filteredEdges = edges.filter(
    (e) => !excluded.has(e.source) && !excluded.has(e.target),
  );
  return buildPipelineSpec(filteredNodes, filteredEdges);
}
