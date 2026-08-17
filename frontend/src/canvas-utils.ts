/** 캔버스 그래프 유틸 — React Flow 컴포넌트와 분리된 순수 로직. */

import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";

/** 현재 그래프에서 미사용인 다음 노드 ID를 반환한다.
 *
 *  모듈 전역 카운터(페이지 로드마다 0 리셋)는 draft/워크스페이스 복원 후
 *  같은 타입 추가 시 기존 ID와 충돌했다 — 기존 ID의 최대 suffix+1로 대체
 *  (.scratch/streamsets-ux/issues/02).
 */
export function nextNodeId(type: string, existingIds: Iterable<string>): string {
  const prefix = `${type}-`;
  let max = 0;
  for (const id of existingIds) {
    if (!id.startsWith(prefix)) continue;
    const suffix = id.slice(prefix.length);
    if (!/^\d+$/.test(suffix)) continue;
    const n = parseInt(suffix, 10);
    if (n > max) max = n;
  }
  return `${type}-${max + 1}`;
}

/** 엣지 ID 채번 — 연결 생성·복제가 같은 규칙을 쓴다.
 *
 *  결정적(deterministic) 규칙이다: 같은 (source, target, 핸들) 조합이면 같은 ID.
 *  React Flow의 ``addEdge``가 동일 연결을 이미 걸러 주므로 중복 ID는 생기지
 *  않고, 타임스탬프가 없어 저장 → 복원 → 재저장에도 ID가 흔들리지 않는다.
 */
export function edgeId(
  source: string,
  target: string,
  sourceHandle?: string | null,
  targetHandle?: string | null,
): string {
  const s = sourceHandle ? `:${sourceHandle}` : "";
  const t = targetHandle ? `:${targetHandle}` : "";
  return `e-${source}${s}-${target}${t}`;
}

export interface Subgraph {
  nodes: Node[];
  edges: Edge[];
}

/** 선택 노드(와 그 **사이의** 엣지)를 복제한다 — 복제(Ctrl+D)·붙여넣기 공통.
 *
 *  - ID는 ``nextNodeId``로 재발급(복제본끼리도 충돌 없게 누적).
 *  - 파라미터 값은 승계하되 JSON 복사로 원본과 객체를 공유하지 않는다.
 *  - 선택 밖으로 나가는 엣지는 버린다 (붙여넣은 조각이 원본에 붙지 않게).
 */
export function cloneSubgraph(
  graph: Subgraph,
  selectedIds: string[],
  offset: { x: number; y: number },
): Subgraph {
  const selected = new Set(selectedIds);
  const picked = graph.nodes.filter((n) => selected.has(n.id));
  const takenIds = graph.nodes.map((n) => n.id);
  const idMap = new Map<string, string>();

  const nodes: Node[] = picked.map((n) => {
    const data = n.data as CanvasNodeData;
    const newId = nextNodeId(data.type, takenIds);
    takenIds.push(newId);
    idMap.set(n.id, newId);
    return {
      ...n,
      id: newId,
      position: { x: n.position.x + offset.x, y: n.position.y + offset.y },
      selected: true,
      dragging: false,
      data: {
        ...data,
        params: JSON.parse(JSON.stringify(data.params ?? {})) as Record<
          string,
          unknown
        >,
        // 실행 상태 배지는 원본의 것이므로 승계하지 않는다.
        status: undefined,
        rowCount: undefined,
        warning: undefined,
      },
    } as Node;
  });

  const edges: Edge[] = graph.edges
    .filter((e) => idMap.has(e.source) && idMap.has(e.target))
    .map((e) => {
      const source = idMap.get(e.source)!;
      const target = idMap.get(e.target)!;
      return {
        ...e,
        id: edgeId(source, target, e.sourceHandle, e.targetHandle),
        source,
        target,
        selected: true,
      };
    });

  return { nodes, edges };
}
