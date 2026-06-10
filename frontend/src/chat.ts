/** AI 패널 클라이언트 — REST(history/reset/restore) + WS(/ws/chat) (ADR 0010) */

const API_BASE = "/api";

const VALID_EVENT_TYPES = new Set([
  "assistant_text",
  "action",
  "done",
  "error",
]);

export interface ChatAction {
  kind: "workspace_written" | "issue_created";
  namespace?: string;
  name?: string;
  created?: boolean;
  snapshot_saved?: boolean;
  path?: string;
  title?: string;
}

export interface ChatEvent {
  type: "assistant_text" | "action" | "done" | "error";
  text?: string;
  action?: ChatAction;
  message?: string;
}

export interface ChatLogEntry {
  at: string;
  role: "user" | "assistant";
  text: string;
  actions?: ChatAction[];
}

/** WS payload → ChatEvent. 알 수 없는 페이로드는 error 이벤트로 강등(패널이 죽지 않게). */
export function parseChatEvent(raw: unknown): ChatEvent {
  let parsed: unknown;
  try {
    parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
  } catch {
    return { type: "error", message: `JSON 파싱 실패: ${String(raw)}` };
  }

  if (
    typeof parsed !== "object" ||
    parsed === null ||
    !("type" in parsed) ||
    typeof (parsed as Record<string, unknown>).type !== "string"
  ) {
    return { type: "error", message: "이벤트 형식 오류: type 필드 없음" };
  }

  const obj = parsed as Record<string, unknown>;
  if (!VALID_EVENT_TYPES.has(obj.type as string)) {
    return {
      type: "error",
      message: `알 수 없는 이벤트 타입: ${String(obj.type)}`,
    };
  }

  return parsed as ChatEvent;
}

export async function getChatHistory(): Promise<ChatLogEntry[]> {
  const res = await fetch(`${API_BASE}/chat/history`);
  if (!res.ok) throw new Error(`getChatHistory 실패: HTTP ${res.status}`);
  return res.json();
}

export async function resetChat(): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/reset`, { method: "POST" });
  if (!res.ok) throw new Error(`resetChat 실패: HTTP ${res.status}`);
}

/** 스냅샷 복원. 404이면 false, 성공이면 true. */
export async function restoreSnapshot(
  namespace: string,
  name: string,
): Promise<boolean> {
  const res = await fetch(`${API_BASE}/chat/restore-snapshot`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ namespace, name }),
  });
  if (res.status === 404) return false;
  if (!res.ok) throw new Error(`restoreSnapshot 실패: HTTP ${res.status}`);
  return true;
}

export interface ChatSocket {
  send(text: string, context?: { workspace?: string }): void;
  close(): void;
}

/** `/ws/chat` WebSocket 연결 + ChatEvent 스트림 수신.
 *  WS URL 방식: workspaces.ts subscribeWorkspaces와 동일하게
 *  `scheme://${window.location.host}/ws/chat` 사용.
 *  연결 실패 시 onClose 호출 — 재연결은 ChatPanel이 담당.
 */
export function connectChat(
  onEvent: (e: ChatEvent) => void,
  onClose?: () => void,
): ChatSocket {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${scheme}//${window.location.host}/ws/chat`;
  const ws = new WebSocket(url);

  ws.onmessage = (e) => {
    const event = parseChatEvent(e.data);
    onEvent(event);
  };

  ws.onerror = () => {
    // onclose가 자동으로 따라옴 — 별도 처리 불요
  };

  ws.onclose = () => {
    onClose?.();
  };

  return {
    send(text: string, context?: { workspace?: string }): void {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ text, context }));
      }
    },
    close(): void {
      ws.close();
    },
  };
}
