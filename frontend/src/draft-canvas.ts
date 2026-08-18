import type { Edge, Node } from "@xyflow/react";

import { scopedKey } from "./user-scope";

export interface DraftCanvas {
  nodes: Node[];
  edges: Edge[];
}

/** 사용자별로 갈린다 (이슈 14 E항) — 미저장 작업 데이터라 계정이 바뀌면 남으면 안 된다. */
const DRAFT_CANVAS_STORAGE_BASE = "swing-trader.draftCanvas";

function storageKey(): string {
  return scopedKey(DRAFT_CANVAS_STORAGE_BASE);
}

export function loadDraftCanvas(): DraftCanvas | null {
  try {
    const raw = localStorage.getItem(storageKey());
    if (!raw) return null;
    return JSON.parse(raw) as DraftCanvas;
  } catch {
    localStorage.removeItem(storageKey());
    return null;
  }
}

// React Flow는 런타임에 노드/엣지에 measured·selected·dragging·width 등
// 내부 상태를 덧붙인다. 이를 그대로 영속하면 복원 시 stale 내부값이 핸들
// 재측정을 막아 엣지가 그려지지 않는다. 의미 있는 그래프 형태만 저장한다.
function sanitizeNode(n: Node): Node {
  return {
    id: n.id,
    type: n.type,
    position: n.position,
    data: n.data,
  } as Node;
}

function sanitizeEdge(e: Edge): Edge {
  const out: Edge = { id: e.id, source: e.source, target: e.target };
  if (e.sourceHandle != null) out.sourceHandle = e.sourceHandle;
  if (e.targetHandle != null) out.targetHandle = e.targetHandle;
  if (e.type != null) out.type = e.type;
  return out;
}

export function persistDraftCanvas(graph: DraftCanvas | null): void {
  if (graph === null) {
    localStorage.removeItem(storageKey());
    return;
  }
  const semantic: DraftCanvas = {
    nodes: graph.nodes.map(sanitizeNode),
    edges: graph.edges.map(sanitizeEdge),
  };
  localStorage.setItem(storageKey(), JSON.stringify(semantic));
}

export function makeDebouncedDraftPersist(
  delayMs: number,
): (graph: DraftCanvas) => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return (graph: DraftCanvas) => {
    if (timer !== undefined) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = undefined;
      persistDraftCanvas(graph);
    }, delayMs);
  };
}
