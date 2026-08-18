/** AI 패널 클라이언트 — REST(history/reset/restore) + WS(/ws/chat) (ADR 0010) */

import { checkAuthAfterFailedHandshake } from "./auth";

const API_BASE = "/api";

const VALID_EVENT_TYPES = new Set([
  "assistant_text",
  "action",
  "done",
  "error",
  "cancelled",
]);

export interface ChatAction {
  kind: "workspace_written" | "issue_created" | "backtest_result_read";
  namespace?: string;
  name?: string;
  created?: boolean;
  snapshot_saved?: boolean;
  path?: string;
  title?: string;
  /** backtest_result_read */
  workspace?: string | null;
  at?: string;
  run_id?: string;
}

export interface ChatEvent {
  type: "assistant_text" | "action" | "done" | "error" | "cancelled";
  text?: string;
  action?: ChatAction;
  message?: string;
  /** error 분류 코드 — 백엔드 판정(문자열 파싱 대신). 현재: "auth_expired" */
  code?: string;
  /** 서버 echo — 이 이벤트가 속한 캔버스 스레드 */
  workspace?: string;
  /** 서버 echo — 이 이벤트가 속한 대화 (클라가 context로 보낸 값) */
  conversation?: string;
}

export interface ChatLogEntry {
  at: string;
  role: "user" | "assistant";
  text: string;
  actions?: ChatAction[];
}

/** 대화 메타 — 목록 드롭다운 표시용 (.scratch/ai-panel-conversations/01) */
export interface ConversationMeta {
  id: string;
  title: string | null;
  created_at: string | null;
  updated_at: string | null;
  message_count: number;
  /** SDK resume 세션ID — 이 대화를 이어가는 키 (표시는 투명성용) */
  session_id: string | null;
}

export interface ConversationList {
  active: string | null;
  conversations: ConversationMeta[];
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

/** 이벤트가 주어진 스레드(캔버스 키 + 대화)의 것인지 — 태그 없으면 현재 것으로 간주. */
export function eventTargetsThread(
  event: ChatEvent,
  threadKey: string,
  conversationId?: string,
): boolean {
  if ((event.workspace ?? threadKey) !== threadKey) return false;
  if (conversationId === undefined) return true;
  return (event.conversation ?? conversationId) === conversationId;
}

export async function getChatHistory(
  workspace: string,
  conversationId?: string,
): Promise<ChatLogEntry[]> {
  const conv = conversationId
    ? `&conversation_id=${encodeURIComponent(conversationId)}`
    : "";
  const res = await fetch(
    `${API_BASE}/chat/history?workspace=${encodeURIComponent(workspace)}${conv}`,
  );
  if (!res.ok) throw new Error(`getChatHistory 실패: HTTP ${res.status}`);
  return res.json();
}

// ── 대화 목록/생성/선택/삭제 (.scratch/ai-panel-conversations/01) ─────────────

export async function listConversations(
  workspace: string,
): Promise<ConversationList> {
  const res = await fetch(
    `${API_BASE}/chat/conversations?workspace=${encodeURIComponent(workspace)}`,
  );
  if (!res.ok) throw new Error(`listConversations 실패: HTTP ${res.status}`);
  return res.json();
}

export async function createConversation(
  workspace: string,
): Promise<ConversationMeta> {
  const res = await fetch(`${API_BASE}/chat/conversations`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ workspace }),
  });
  if (!res.ok) throw new Error(`createConversation 실패: HTTP ${res.status}`);
  return res.json();
}

export async function selectConversation(
  workspace: string,
  conversationId: string,
): Promise<ConversationMeta> {
  const res = await fetch(`${API_BASE}/chat/conversations/select`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ workspace, conversation_id: conversationId }),
  });
  if (!res.ok) throw new Error(`selectConversation 실패: HTTP ${res.status}`);
  return res.json();
}

export async function deleteConversation(
  workspace: string,
  conversationId: string,
): Promise<void> {
  const res = await fetch(
    `${API_BASE}/chat/conversations/${encodeURIComponent(conversationId)}` +
      `?workspace=${encodeURIComponent(workspace)}`,
    { method: "DELETE" },
  );
  if (!res.ok) throw new Error(`deleteConversation 실패: HTTP ${res.status}`);
}

// resetChat은 대화 다중화로 UI 경로가 소멸해 제거 — 서버 POST /chat/reset은
// 하위호환으로 남아 있다 (활성 대화 아카이브 의미).

// ── Claude 연결 (.scratch/ai-panel-conversations/04) ──────────────────────────

/** `claude auth status --json`이 알려주는 계정 — 누구로 연결됐는지 표시용. */
export interface ClaudeAccount {
  email: string | null;
  org_name: string | null;
  subscription_type: string | null;
  auth_method: string | null;
}

export interface ClaudeAuthStatus {
  /** 하위호환 필드 — 싼 조회에서는 로그인 여부, 검증 후에는 실호출 결과. */
  connected: boolean;
  detail: string;
  token_saved: boolean;
  /** `auth status --json`의 loggedIn — 자격이 등록돼 있는가. */
  logged_in: boolean;
  /** null=실호출 미검증, true/false=`claude -p` 결과. */
  verified: boolean | null;
  account: ClaudeAccount | null;
  /** 데스크톱 콘솔 창 자동 열기 지원 여부 — 보조 수단이라 없으면 버튼을 감춘다. */
  console_supported: boolean;
}

/** 터미널에 붙여넣을 장기 토큰 발급 명령 — 서버 스트리밍이 불가한 이유는
 *  backend `chat/auth.py` 모듈 독스트링 참조(setup-token은 raw-mode TTY 강제). */
export const SETUP_TOKEN_COMMAND = "claude setup-token";

/** 싼 조회 — 즉시 응답(모델 호출 없음). 계정 식별 + 로그인 여부. */
export async function getClaudeAuthStatus(): Promise<ClaudeAuthStatus> {
  const res = await fetch(`${API_BASE}/chat/claude-auth/status`);
  if (!res.ok) throw new Error(`상태 확인 실패: HTTP ${res.status}`);
  return res.json();
}

/** 비싼 검증 — `claude -p` 1회로 액세스 토큰이 실제로 살아 있는지 확인한다. */
export async function verifyClaudeConnection(): Promise<ClaudeAuthStatus> {
  const res = await fetch(`${API_BASE}/chat/claude-auth/verify`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`호출 테스트 실패: HTTP ${res.status}`);
  return res.json();
}

/** 장기 토큰 저장 — 성공 시 저장 직후 연결 판정을 함께 반환. */
export async function saveClaudeToken(token: string): Promise<ClaudeAuthStatus> {
  const res = await fetch(`${API_BASE}/chat/claude-auth/token`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token }),
  });
  if (!res.ok) throw new Error(`토큰 저장 실패: HTTP ${res.status}`);
  return res.json();
}

export async function deleteClaudeToken(): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/claude-auth/token`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`토큰 삭제 실패: HTTP ${res.status}`);
}

export async function openClaudeLogin(
  mode: "login" | "setup-token",
): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/claude-auth/open-login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ mode }),
  });
  if (!res.ok) throw new Error(`로그인 창 열기 실패: HTTP ${res.status}`);
}

const AUTH_ERROR_MARKERS = [
  "401",
  "authenticate",
  "not logged in",
  "invalid bearer token",
  "authentication",
];

/** 백엔드가 error 이벤트에 싣는 인증 실패 분류 코드 (chat/auth.py와 동일 값). */
export const AUTH_ERROR_CODE = "auth_expired";

/** 이 이벤트가 Claude 인증 실패인가 — 백엔드 코드 우선, 메시지 모양은 폴백.
 *
 *  폴백을 남기는 이유: 코드를 싣지 않는 옛 서버(또는 SDK가 401 본문을
 *  assistant_text로만 흘리는 경로)에서도 안내가 사라지면 안 되기 때문. */
export function isAuthError(event: ChatEvent): boolean {
  if (event.type !== "error") return false;
  if (event.code === AUTH_ERROR_CODE) return true;
  return authReconnectHint(event.message ?? "") !== null;
}

/** 에러 메시지가 Claude 인증 실패면 재연결 안내 문구, 아니면 null. */
export function authReconnectHint(message: string): string | null {
  const lower = message.toLowerCase();
  if (!AUTH_ERROR_MARKERS.some((m) => lower.includes(m))) return null;
  return "Claude 연결이 끊긴 것 같아요 — 설정(⚙)의 [Claude 연결]에서 재연결하세요.";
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
  send(text: string, context: { workspace: string; conversation?: string }): void;
  /** 진행 중 턴 즉시 중단 요청 — 서버가 cancelled 이벤트로 응답. */
  cancel(): void;
  /** 백오프 대기를 건너뛰고 즉시 재연결 시도 — 수동 [재연결] 버튼용. */
  reconnectNow(): void;
  /** 명시 종료 — 재연결 타이머 정리, 이후 onStatus 호출 없음. */
  close(): void;
}

const BACKOFF_MS = [1000, 2000, 4000, 8000];

/** `/ws/chat` WebSocket 연결 + ChatEvent 스트림 수신.
 *  끊김 시 자동 backoff 재연결 — subscribeWorkspaces(workspaces.ts)와 동형.
 *  백엔드보다 페이지가 먼저 뜨는 기동 순서 레이스에서도 스스로 복구한다.
 *  onStatus(true)=연결 수립(onopen), onStatus(false)=끊김(자동 재시도 진행 중).
 */
export function connectChat(
  onEvent: (e: ChatEvent) => void,
  onStatus?: (connected: boolean) => void,
): ChatSocket {
  let attempt = 0;
  let ws: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const connect = (): void => {
    if (closed) return;
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${scheme}//${window.location.host}/ws/chat`);
    // 핸드셰이크가 성립했는지 — 성립 전 close는 인증 거부일 수 있다 (이슈 13).
    let opened = false;
    ws.onopen = () => {
      opened = true;
      attempt = 0; // 성공 — backoff 초기화
      onStatus?.(true);
    };
    ws.onmessage = (e) => {
      onEvent(parseChatEvent(e.data));
    };
    ws.onerror = () => {
      // onclose가 자동으로 따라옴 — 별도 처리 불요
    };
    ws.onclose = () => {
      if (closed) return;
      onStatus?.(false);
      // onopen 없이 닫혔다 = 핸드셰이크 거부. 세션 만료라면 무한 재연결만 보게
      // 되므로 인증 상태를 되물어 로그인 화면으로 넘긴다 (이슈 13).
      if (!opened) checkAuthAfterFailedHandshake();
      const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
      attempt += 1;
      retryTimer = setTimeout(connect, delay);
    };
  };

  connect();

  return {
    send(text: string, context: { workspace: string; conversation?: string }): void {
      if (ws !== null && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ text, context }));
      }
    },
    cancel(): void {
      if (ws !== null && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "cancel" }));
      }
    },
    reconnectNow(): void {
      if (closed) return;
      attempt = 0;
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
        connect();
        return;
      }
      if (ws === null || ws.readyState === WebSocket.CLOSED) {
        connect();
      }
      // CONNECTING/OPEN이면 이미 진행 중 — no-op
    },
    close(): void {
      closed = true;
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
      }
      ws?.close();
      ws = null;
    },
  };
}
