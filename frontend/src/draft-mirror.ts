/** draft 서버 미러 클라이언트 (.scratch/ai-panel-conversations/02).
 *
 *  캔버스의 draft 그래프를 백엔드(`PUT /api/draft`)로 디바운스 push해 AI 패널
 *  도구(read/write_workspace의 "draft" 슬롯)가 현재 구성을 읽을 수 있게 한다.
 *  localStorage 오토세이브(draft-canvas.ts — 위치 보존·복원용)와 별개 채널.
 */

import type { PipelineSpec } from "./types";

const API_BASE = "/api";

export interface DraftMirror {
  namespace: "draft";
  name: "draft";
  spec: PipelineSpec;
  updated_at?: string;
}

/** 서버 draft 미러 조회. 404(아직 push 전)는 null — 정상 상태. */
export async function getDraft(): Promise<DraftMirror | null> {
  const res = await fetch(`${API_BASE}/draft`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`getDraft 실패: HTTP ${res.status}`);
  return res.json();
}

export async function putDraft(spec: PipelineSpec): Promise<void> {
  const res = await fetch(`${API_BASE}/draft`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ spec }),
  });
  if (!res.ok) throw new Error(`putDraft 실패: HTTP ${res.status}`);
}

export interface DebouncedDraftPush {
  (spec: PipelineSpec): void;
  /** 대기 중 push 폐기 — AI가 draft를 쓴 직후(배지 표시 중) 로컬 상태가
   *  미러를 되덮는 last-write-wins 파괴를 막는다 (멀티에이전트 리뷰 확정). */
  cancel(): void;
}

/** 변경 시 디바운스 push — 미러는 best-effort (실패 무시, 다음 변경이 재시도). */
export function makeDebouncedDraftPush(delayMs: number): DebouncedDraftPush {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const push = (spec: PipelineSpec): void => {
    if (timer !== undefined) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = undefined;
      void putDraft(spec).catch(() => {});
    }, delayMs);
  };
  push.cancel = (): void => {
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  };
  return push;
}
