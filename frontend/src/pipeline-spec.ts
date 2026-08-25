import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import { ROLE_PORTS, type NodeMeta, type PipelineSpec } from "./types";

export function buildPipelineSpec(
  nodes: Node[],
  edges: Edge[],
  timeframe?: string,
): PipelineSpec {
  const spec: PipelineSpec = {
    nodes: nodes.map((n) => {
      const data = n.data as CanvasNodeData;
      const nodeSpec: PipelineSpec["nodes"][number] = {
        id: n.id,
        type: data.type,
        params: data.params,
      };
      // 우회일 때만 키를 싣는다 — 우회 없는 스펙은 이 기능 도입 전과
      // 바이트 단위로 같아야 (드래프트 미러·이력 diff의 잡음 방지).
      if (data.disabled) nodeSpec.disabled = true;
      return nodeSpec;
    }),
    edges: edges.map((e) => {
      const edgeSpec: PipelineSpec["edges"][number] = {
        source: e.source,
        target: e.target,
      };
      // 역할 포트 배선 보존 (ADR 0008/0013) — targetHandle이 역할 이름일 때만
      // target_port로 직렬화. 그 외 핸들·핸들 없음은 도입 전과 같은 형태.
      // 이 매핑이 없으면 AI가 만든 4역할 스펙을 캔버스에서 열고 저장하는
      // 순간 역할 배선이 조용히 발굴로 납작해졌다 (기존 갭).
      // "발굴"은 생략이 정준형 — 백엔드가 target_port=None을 발굴로 해석하므로
      // 키를 안 실어야 옛 스펙과 바이트 동일이 유지된다.
      if (
        e.targetHandle &&
        e.targetHandle !== "발굴" &&
        (ROLE_PORTS as readonly string[]).includes(e.targetHandle)
      ) {
        edgeSpec.target_port = e.targetHandle;
      }
      return edgeSpec;
    }),
  };
  // 기본값 "D"면 키 생략 — 기존 스펙과 바이트 동일 (disabled 규약).
  if (timeframe && timeframe !== "D") spec.timeframe = timeframe;
  return spec;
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
): { nodes: Node[]; edges: Edge[]; timeframe: string } {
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

  const categoryById = new Map(
    spec.nodes.map((n) => [n.id, metaByType.get(n.type)?.category]),
  );
  const edges: Edge[] = spec.edges.map((e, i) => {
    const edge: Edge = {
      id: `e${i}-${e.source}-${e.target}`,
      source: e.source,
      target: e.target,
    };
    // 역할 포트 → targetHandle (buildPipelineSpec의 역방향). 메타 노드는 이제
    // 무명 핸들 없이 역할 핸들 4개만 가지므로, 키 없는 엣지(=발굴)도 메타가
    // 대상이면 "발굴" 핸들에 명시적으로 붙인다 — 안 붙이면 React Flow가 엣지를
    // 그리지 못한다 (하위호환의 핵심).
    const port =
      e.target_port ??
      (categoryById.get(e.target) === "meta" ? "발굴" : undefined);
    if (port) {
      edge.targetHandle = port;
      edge.id = `e${i}-${e.source}-${e.target}:${port}`;
    }
    return edge;
  });

  // 키 없는 옛 스펙 = "D"(일봉). 캔버스 상태는 항상 명시 문자열로 정규화.
  return { nodes, edges, timeframe: spec.timeframe ?? "D" };
}
