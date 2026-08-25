import type { Edge, Node } from "@xyflow/react";

import { scopedKey } from "./user-scope";

export interface DraftCanvas {
  nodes: Node[];
  edges: Edge[];
  /** 실행 봉 단위 (ADR 0013/0014). 옛 저장분 부재 = "D". */
  timeframe?: string;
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
  if (graph.timeframe && graph.timeframe !== "D") {
    semantic.timeframe = graph.timeframe; // 기본값 생략 규약 (스펙 직렬화와 동일)
  }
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
    // 캔버스를 비웠으면 "어느 캔버스인가"라는 라벨도 함께 무효다 —
    // 남기면 빈 캔버스에 user/foo가 붙어 또 다른 거짓말이 된다.
    localStorage.removeItem(selectedKey());
    localStorage.removeItem(SELECTED_WORKSPACE_STORAGE_BASE);
  } catch {
    // 저장소 접근 불가 — 지울 것도 없다
  }
}

// ── 열려 있는 워크스페이스 선택 (감사 F-7) ─────────────────────────────────
//
// 캔버스 **내용**은 위의 드래프트 저장으로 새로고침을 넘어 살아남는데, "이게
// 어느 캔버스인가"라는 라벨은 메모리에만 있었다. 그래서 저장해 둔 워크스페이스를
// 열어 두고 새로고침하면 같은 내용이 `— 드래프트 (저장 안 됨)`으로 보였다.
// 저장된 것이 미저장 초안처럼 보이는 것은 사용자에게 "잃어버렸나?"이고, 그
// 상태로 [저장]을 누르면 이름을 다시 묻는다.
//
// **user/\* 만 저장한다.** claude/\*는 위 persistDraft가 의도적으로 건너뛰므로
// (read-only 캔버스를 드래프트에 섞지 않는다) 브라우저에 그 내용이 없다.
// 라벨만 복원하면 "claude/x라고 쓰여 있는데 화면은 다른 그래프"가 되어 지금보다
// 더 나쁜 거짓말이 된다. claude/\*는 종전대로 드래프트로 떨어진다 — 그때는
// 라벨과 내용이 서로 맞는다.
export interface SelectedWorkspace {
  namespace: "user";
  name: string;
}

/** 작업 데이터의 일부라 사용자별로 갈린다 (draftCanvas와 같은 이유). */
const SELECTED_WORKSPACE_STORAGE_BASE = "swing-trader.selectedWorkspace";

function selectedKey(): string {
  return scopedKey(SELECTED_WORKSPACE_STORAGE_BASE);
}

export function loadSelectedWorkspace(): SelectedWorkspace | null {
  try {
    const raw = localStorage.getItem(selectedKey());
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SelectedWorkspace>;
    // 저장 규약을 만족하지 않는 값은 없는 것으로 — 옛 형식·손상 대비.
    if (parsed?.namespace !== "user") return null;
    if (typeof parsed.name !== "string" || parsed.name === "") return null;
    return { namespace: "user", name: parsed.name };
  } catch {
    localStorage.removeItem(selectedKey());
    return null;
  }
}

/** user/\* 만 기록한다. draft(null)·claude/\*는 기록을 **지운다**. */
export function persistSelectedWorkspace(
  ref: { namespace: string; name: string } | null,
): void {
  try {
    if (ref === null || ref.namespace !== "user") {
      localStorage.removeItem(selectedKey());
      return;
    }
    localStorage.setItem(
      selectedKey(),
      JSON.stringify({ namespace: "user", name: ref.name }),
    );
  } catch {
    // 저장소 접근 불가 — 선택 복원은 편의 기능이라 조용히 포기한다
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
