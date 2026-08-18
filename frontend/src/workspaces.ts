/** Claude–Canvas 워크스페이스 동기화 (ADR 0007) — 프론트 API 클라이언트 +
 *  복제 이름 충돌 회피 헬퍼.
 */

import type { PipelineSpec } from "./types";
import { checkAuthAfterFailedHandshake } from "./auth";

const API_BASE = "/api";

export type WorkspaceNamespace = "user" | "claude";

export interface Workspace {
  namespace: WorkspaceNamespace;
  name: string;
  spec: PipelineSpec;
  label: string | null;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceMeta {
  namespace: WorkspaceNamespace;
  name: string;
  label: string | null;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceUpsert {
  spec: PipelineSpec;
  label?: string | null;
  description?: string | null;
}

/** ``base`` 이름이 ``existingNames``에 있으면 첫 빈 ``base-N`` 후보(N≥2)를 반환.
 *  복제 액션에서 ``user/<claude-name>`` 충돌 시 자동 suffix에 쓰인다.
 *
 *  - `nextAvailableName("h1", [])` → `"h1"`
 *  - `nextAvailableName("h1", ["h1"])` → `"h1-2"`
 *  - `nextAvailableName("h1", ["h1", "h1-2", "h1-5"])` → `"h1-3"` (첫 빈 자리)
 */
export function nextAvailableName(
  base: string,
  existingNames: string[],
): string {
  const taken = new Set(existingNames);
  if (!taken.has(base)) return base;
  for (let i = 2; ; i++) {
    const candidate = `${base}-${i}`;
    if (!taken.has(candidate)) return candidate;
  }
}

/** 저장 이름 판정 결과 — WorkspaceMenu 저장 버튼이 소비. */
export type SaveNameResolution =
  | { kind: "cancelled" }
  | { kind: "invalid" }
  | { kind: "save"; name: string }
  | { kind: "needs-confirm"; name: string };

/** 저장 입력 이름을 판정한다 (비파괴 저장 UX — .scratch/streamsets-ux/issues/01).
 *
 *  - prompt 취소(null)/공백 → cancelled
 *  - 이름 규약 `[a-zA-Z0-9_-]+` 위반 → invalid
 *  - "현재 열린 워크스페이스가 아닌" 기존 user/* 이름과 충돌 → needs-confirm
 *    (백엔드가 덮어쓰기 직전 스냅샷을 남기지만, 의도 확인은 프론트 몫)
 *  - 그 외 → save
 */
export function resolveSaveName(
  input: string | null,
  currentName: string | null,
  existingUserNames: string[],
): SaveNameResolution {
  if (input === null) return { kind: "cancelled" };
  const name = input.trim();
  if (!name) return { kind: "cancelled" };
  if (!/^[a-zA-Z0-9_-]+$/.test(name)) return { kind: "invalid" };
  if (name !== currentName && existingUserNames.includes(name)) {
    return { kind: "needs-confirm", name };
  }
  return { kind: "save", name };
}

export async function listWorkspaces(
  prefix: WorkspaceNamespace,
): Promise<WorkspaceMeta[]> {
  const res = await fetch(`${API_BASE}/workspaces?prefix=${prefix}`);
  if (!res.ok) throw new Error(`listWorkspaces failed: HTTP ${res.status}`);
  return res.json();
}

export async function getWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
): Promise<Workspace> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`);
  if (!res.ok) throw new Error(`getWorkspace failed: HTTP ${res.status}`);
  return res.json();
}

export async function putWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
  body: WorkspaceUpsert,
): Promise<Workspace> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`putWorkspace failed: HTTP ${res.status}`);
  return res.json();
}

export async function deleteWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
): Promise<void> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`deleteWorkspace failed: HTTP ${res.status}`);
}

// ── WebSocket push (ADR 0007 결정 5번, slice 3) ──

export interface WorkspaceEvent {
  type: "workspace_upserted" | "workspace_deleted";
  namespace: WorkspaceNamespace;
  name: string;
  updated_at: string;
}

export interface WorkspaceSubscription {
  /** 명시 종료 — 재연결 timer도 정리, onEvent 더 이상 호출 안 함. */
  close(): void;
}

const BACKOFF_MS = [1000, 2000, 4000, 8000];

/** `/ws/workspaces?prefix={namespace}` 구독 + 끊김 시 자동 backoff 재연결.
 *  ADR 0007 결정 5번 (별도 채널, 누락 이벤트 replay 없음, 단순 재구독).
 *
 *  @param prefix 구독 namespace ("user" | "claude")
 *  @param onEvent 이벤트 콜백 — 파싱된 WorkspaceEvent
 *  @returns close() — 명시 종료 핸들
 */
export function subscribeWorkspaces(
  prefix: WorkspaceNamespace,
  onEvent: (event: WorkspaceEvent) => void,
): WorkspaceSubscription {
  let attempt = 0;
  let ws: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const connect = (): void => {
    if (closed) return;
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${scheme}//${window.location.host}/ws/workspaces?prefix=${prefix}`;
    ws = new WebSocket(url);
    // 핸드셰이크가 성립했는지 — 성립 전 close는 인증 거부일 수 있다 (이슈 13).
    let opened = false;
    ws.onopen = () => {
      opened = true;
      attempt = 0; // 성공 — backoff 초기화
    };
    ws.onmessage = (e) => {
      try {
        const parsed = JSON.parse(e.data) as WorkspaceEvent;
        onEvent(parsed);
      } catch {
        /* malformed event — silently drop */
      }
    };
    ws.onclose = () => {
      if (closed) return;
      // onopen 없이 닫혔다 = 핸드셰이크 거부 → 인증 상태 재확인 (이슈 13).
      if (!opened) checkAuthAfterFailedHandshake();
      const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
      attempt += 1;
      retryTimer = setTimeout(connect, delay);
    };
    ws.onerror = () => {
      // onclose가 자동으로 따라옴 — 별도 처리 불요
    };
  };

  connect();

  return {
    close: () => {
      closed = true;
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
      }
      if (ws !== null) {
        ws.close();
        ws = null;
      }
    },
  };
}
