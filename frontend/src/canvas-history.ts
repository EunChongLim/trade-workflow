/** 캔버스 undo/redo 히스토리 — React와 분리된 순수 로직.
 *
 *  히스토리가 전무한 상태에서 ``deleteKeyCode``에 Backspace가 활성이라
 *  포커스가 빠진 Backspace 한 번이 노드를 영구 삭제했다. 편집 도구의 최소
 *  안전망 (.scratch/product-benchmark/issues/02 C항).
 *
 *  대상은 노드/엣지 **구조 변경**(추가·삭제·이동·연결)뿐이다. 파라미터 값
 *  편집은 ``structureSignature``가 무시하므로 별도 undo 단위를 만들지 않는다.
 */

import type { Edge, Node } from "@xyflow/react";

export interface CanvasSnapshot {
  nodes: Node[];
  edges: Edge[];
}

export interface CanvasHistory {
  /** 과거 상태들 — 마지막 원소가 '직전'. */
  past: CanvasSnapshot[];
  /** undo로 되돌린 상태들 — 첫 원소가 '다음 redo 대상'. */
  future: CanvasSnapshot[];
}

/** 스택 상한 — 넘으면 가장 오래된 것부터 버린다. */
export const HISTORY_LIMIT = 50;

export const EMPTY_HISTORY: CanvasHistory = { past: [], future: [] };

/** 구조 지문 — 이 값이 바뀔 때만 히스토리에 기록한다.
 *  좌표는 정수로 반올림(드래그 중 소수점 흔들림 무시), 파라미터는 제외. */
export function structureSignature(nodes: Node[], edges: Edge[]): string {
  const nodePart = nodes
    .map(
      (n) =>
        `${n.id}:${n.type ?? ""}:${Math.round(n.position?.x ?? 0)}:${Math.round(
          n.position?.y ?? 0,
        )}`,
    )
    .sort()
    .join("|");
  const edgePart = edges
    .map(
      (e) =>
        `${e.source}>${e.target}:${e.sourceHandle ?? ""}:${e.targetHandle ?? ""}`,
    )
    .sort()
    .join("|");
  return `${nodePart}#${edgePart}`;
}

/** 캔버스 커밋 하나를 어떻게 처리할지 — 디바운스 기록 루프의 상태 전이.
 *
 *  - ``skip``   undo/redo·캔버스 교체 적용분. 기록하지 않고 baseline만 옮긴다.
 *  - ``rebase`` 구조가 baseline과 같다(파라미터만 바뀌었거나 원상복귀).
 *               **대기 중인 기록 예약을 취소**하고 baseline만 갱신한다.
 *  - ``record`` 구조가 바뀌었다 — 디바운스 후 기록을 예약한다.
 *
 *  ``rebase``에서 예약을 취소하지 않으면, 드래프트 엣지 복원처럼 "지문이 한 번
 *  어긋났다가 되돌아오는" 커밋 순서에서 아무 편집도 없는 항목이 히스토리에
 *  쌓인다(갓 로드한 앱에서 undo 버튼이 활성화되는 실버그).
 */
export type HistoryAdvance = "skip" | "rebase" | "record";

export function advanceHistory(
  signature: string,
  baselineSignature: string,
  skipRecord: boolean,
): HistoryAdvance {
  if (skipRecord) return "skip";
  return signature === baselineSignature ? "rebase" : "record";
}

export function canUndo(history: CanvasHistory): boolean {
  return history.past.length > 0;
}

export function canRedo(history: CanvasHistory): boolean {
  return history.future.length > 0;
}

/** 구조 변경 직전 상태를 기록한다. 새 편집이므로 redo 스택은 비운다. */
export function recordSnapshot(
  history: CanvasHistory,
  before: CanvasSnapshot,
): CanvasHistory {
  const past = [...history.past, before];
  return {
    past: past.length > HISTORY_LIMIT ? past.slice(past.length - HISTORY_LIMIT) : past,
    future: [],
  };
}

export interface HistoryStep {
  history: CanvasHistory;
  /** 캔버스에 적용할 상태. */
  snapshot: CanvasSnapshot;
}

/** ``live``는 현재 캔버스 상태 — redo용으로 future에 보관한다. */
export function undo(
  history: CanvasHistory,
  live: CanvasSnapshot,
): HistoryStep | null {
  if (history.past.length === 0) return null;
  const snapshot = history.past[history.past.length - 1];
  return {
    history: {
      past: history.past.slice(0, -1),
      future: [live, ...history.future],
    },
    snapshot,
  };
}

export function redo(
  history: CanvasHistory,
  live: CanvasSnapshot,
): HistoryStep | null {
  if (history.future.length === 0) return null;
  const [snapshot, ...rest] = history.future;
  return {
    history: {
      past: [...history.past, live],
      future: rest,
    },
    snapshot,
  };
}
