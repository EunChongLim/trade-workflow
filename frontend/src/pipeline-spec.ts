import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import type { NodeMeta, PipelineSpec } from "./types";

export function buildPipelineSpec(nodes: Node[], edges: Edge[]): PipelineSpec {
  return {
    nodes: nodes.map((n) => {
      const data = n.data as CanvasNodeData;
      const spec: PipelineSpec["nodes"][number] = {
        id: n.id,
        type: data.type,
        params: data.params,
      };
      // 우회일 때만 키를 싣는다 — 우회 없는 스펙은 이 기능 도입 전과
      // 바이트 단위로 같아야 (드래프트 미러·이력 diff의 잡음 방지).
      if (data.disabled) spec.disabled = true;
      return spec;
    }),
    edges: edges.map((e) => ({
      source: e.source,
      target: e.target,
    })),
  };
}

/** 위상정렬 깊이별 x 좌표 — 같은 깊이 노드는 세로로 쌓는다. dagre 같은 정밀
 *  레이아웃은 OOS (별 작업) — 단순 grid로 시작. */
function computePositions(
  spec: PipelineSpec,
): Map<string, { x: number; y: number }> {
  const X_BASE = 80;
  const Y_BASE = 80;
  const DX = 220;
  const DY = 120;

  const inDegree = new Map<string, number>();
  const adjacency = new Map<string, string[]>();
  for (const n of spec.nodes) {
    inDegree.set(n.id, 0);
    adjacency.set(n.id, []);
  }
  for (const e of spec.edges) {
    inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
    adjacency.get(e.source)?.push(e.target);
  }

  const depth = new Map<string, number>();
  const queue: string[] = [];
  for (const [id, d] of inDegree) {
    if (d === 0) {
      depth.set(id, 0);
      queue.push(id);
    }
  }
  // Longest-path 깊이 — 같은 노드가 여러 source로 도달 가능하면 가장 깊은 값 유지.
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const curDepth = depth.get(cur)!;
    for (const next of adjacency.get(cur) ?? []) {
      const existingDepth = depth.get(next);
      const newDepth = curDepth + 1;
      if (existingDepth === undefined || newDepth > existingDepth) {
        depth.set(next, newDepth);
        queue.push(next);
      }
    }
  }

  const byDepth = new Map<number, string[]>();
  for (const [id, d] of depth) {
    if (!byDepth.has(d)) byDepth.set(d, []);
    byDepth.get(d)!.push(id);
  }
  // 사이클이 있으면 depth가 없는 노드 — 0으로 fallback (현재 PipelineSpec은 DAG 가정).
  for (const n of spec.nodes) {
    if (!depth.has(n.id)) {
      if (!byDepth.has(0)) byDepth.set(0, []);
      byDepth.get(0)!.push(n.id);
    }
  }

  const positions = new Map<string, { x: number; y: number }>();
  for (const [d, ids] of byDepth) {
    ids.forEach((id, i) => {
      positions.set(id, { x: X_BASE + d * DX, y: Y_BASE + i * DY });
    });
  }
  return positions;
}

/** 현재 캔버스(React Flow nodes/edges)에 grid 배치를 재적용할 위치 맵을 계산.
 *  수동 '정렬' 버튼용 — 로드 시에만 돌던 computePositions의 재사용
 *  (.scratch/streamsets-ux/issues/02). */
export function computeCanvasPositions(
  nodes: Node[],
  edges: Edge[],
): Map<string, { x: number; y: number }> {
  return computePositions(buildPipelineSpec(nodes, edges));
}

/** PipelineSpec → React Flow {nodes, edges}. label/category는 ``library``(NodeMeta[])에서
 *  type으로 조회 (백엔드 등록 정보). 위치는 위상정렬 깊이로 자동 grid 배치. */
export function pipelineSpecToCanvas(
  spec: PipelineSpec,
  library: NodeMeta[],
): { nodes: Node[]; edges: Edge[] } {
  const metaByType = new Map(library.map((m) => [m.type, m]));
  const positions = computePositions(spec);

  const nodes: Node[] = spec.nodes.map((n) => {
    const meta = metaByType.get(n.type);
    const data: CanvasNodeData = {
      label: meta?.display_name ?? n.type,
      type: n.type,
      category: meta?.category ?? "source",
      params: n.params ?? {},
      // 키 없는 옛 스펙 = 활성(false). 캔버스 데이터는 항상 boolean으로 정규화.
      disabled: n.disabled === true,
    };
    return {
      id: n.id,
      type: "swingNode",
      position: positions.get(n.id) ?? { x: 80, y: 80 },
      data,
    };
  });

  const edges: Edge[] = spec.edges.map((e, i) => ({
    id: `e${i}-${e.source}-${e.target}`,
    source: e.source,
    target: e.target,
  }));

  return { nodes, edges };
}
