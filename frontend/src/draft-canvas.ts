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

/** 드래프트 캔버스를 비운다 — 전역 에러 바운더리의 탈출구 (기능검증 D1).
 *
 *  깨진 드래프트가 매 로드마다 앱을 죽이면 새로고침은 같은 화면만 반복한다.
 *  이 함수가 그 영속 데이터를 지워 다음 로드를 빈 캔버스로 시작하게 한다.
 *  서버에 저장된 워크스페이스는 건드리지 않는다 — 지워지는 건 이 브라우저에
 *  임시 저장된 편집 중 캔버스뿐이다.
 *
 *  현재 사용자 키와 사용자 축이 없던 시절의 옛 키를 함께 치운다(다른 사용자의
 *  드래프트는 건드리지 않는다). 바운더리에서 불리므로 저장소 접근이 막힌
 *  환경(프라이빗 모드 등)에서도 예외를 밖으로 내보내지 않는다.
 */
export function clearDraftCanvas(): void {
  try {
    localStorage.removeItem(storageKey());
    localStorage.removeItem(DRAFT_CANVAS_STORAGE_BASE);
  } catch {
    // 저장소 접근 불가 — 지울 것도 없다
  }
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
