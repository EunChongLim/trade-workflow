/** AI 패널 클라이언트 — REST(history/reset/restore) + WS(/ws/chat) (ADR 0010) */

import { checkAuthAfterFailedHandshake } from "./auth";

const API_BASE = "/api";

const VALID_EVENT_TYPES = new Set([
  "assistant_text",
  "action",
  // tool_progress는 여기 없었다가 있었다가 다시 없다 — run_backtest가 턴
  // 밖 배경 스레드로 옮겨가면서(Task C1) 백엔드가 이 이벤트를 아예 그만
  // 보낸다(진행은 GET /runs/active 폴링으로 대체, LabView가 소비한다).
  "done",
  "error",
  "cancelled",
]);

export interface ChatAction {
  kind:
    | "workspace_written"
    | "issue_created"
    | "backtest_result_read"
    | "backtest_started"
    | "node_build_requested";
  namespace?: string;
  name?: string;
  created?: boolean;
  snapshot_saved?: boolean;
  path?: string;
  title?: string;
  /** backtest_result_read / backtest_started */
  workspace?: string | null;
  at?: string;
  /** backtest_result_read — 읽어온 실행 기록의 run_history run_id. */
  run_id?: string;
  /** backtest_started — 이 배경 작업 자체의 식별자다. run_history의 진짜
   *  run_id가 아니다(그건 완료 후 GET /runs/active의 result.run_id에만
   *  있다 — 혼동하면 /run-history/{id}가 404 난다). 완료·과최적화 경고는
   *  이 kind가 아니라 /runs/active 폴링(ActiveRunPanel)이 담당한다 —
   *  시작 시점엔 in_sample_repeat 자체가 아직 존재하지 않기 때문. */
  job_id?: string;
  /** backtest_started — 항상 "started". 결과는 아직 없다. */
  status?: string;
  /** node_build_requested — 빌드 승인 카드의 대상 (ADR 0015). */
  build_id?: string;
}

// ── 노드 빌드 (ADR 0015) — 카드가 서버 상태를 진실원본으로 그린다 ──────────

export interface NodeBuildSnapshot {
  build_id: string | null;
  title: string | null;
  status:
    | "pending_approval"
    | "building"
    | "ready"
    | "failed"
    | "rejected"
    | null;
  stage: "building" | "testing" | "retrying" | "merging" | null;
  error: string | null;
  commit: string | null;
  issue_path: string | null;
}

export async function getActiveNodeBuild(): Promise<NodeBuildSnapshot> {
  const res = await fetch(`${API_BASE}/node-builds/active`);
  if (!res.ok) throw new Error(`node-builds/active 실패: HTTP ${res.status}`);
  return (await res.json()) as NodeBuildSnapshot;
}

export async function approveNodeBuild(buildId: string): Promise<NodeBuildSnapshot> {
  const res = await fetch(`${API_BASE}/node-builds/${buildId}/approve`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`빌드 승인 실패: HTTP ${res.status}`);
  return (await res.json()) as NodeBuildSnapshot;
}

export async function rejectNodeBuild(buildId: string): Promise<NodeBuildSnapshot> {
  const res = await fetch(`${API_BASE}/node-builds/${buildId}/reject`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`빌드 거절 실패: HTTP ${res.status}`);
  return (await res.json()) as NodeBuildSnapshot;
}

/** 대화 동반 이동 — 생성 카드 [열기]의 실체 (백엔드 move_conversation). */
export async function moveConversation(
  fromWorkspace: string,
  toWorkspace: string,
  conversationId: string,
): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/conversations/move`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      from_workspace: fromWorkspace,
      to_workspace: toWorkspace,
      conversation_id: conversationId,
    }),
  });
  if (!res.ok) throw new Error(`대화 이동 실패: HTTP ${res.status}`);
}

/** ns/name 카드를 캔버스 키로 — draft 미러는 "draft" 단일 키. */
export function workspaceKeyOf(namespace: string, name: string): string {
  return namespace === "draft" ? "draft" : `${namespace}/${name}`;
}

/**
 * 행동 카드의 [열기] — AI가 **새로 만든** 캔버스(created=true)라면 현재 대화를
 * 그 캔버스로 먼저 이동시킨다("대화가 작업을 따라간다"). 캔버스 전환 후에도
 * 같은 대화·같은 SDK 세션으로 이어지게 하는 조치다(2026-08-27 사용자 보고:
 * 열기 순간 대화가 원 캔버스에 남아 사라진 것처럼 보였다).
 *
 * 이동 실패·대화 없음·수정 카드에서는 이동 없이 열기만 한다 — 열기는 절대
 * 막히면 안 된다(이동은 편의, 열기는 기능).
 */
export async function openWorkspaceFromCard(opts: {
  namespace: string;
  name: string;
  action?: ChatAction;
  fromWorkspace: string;
  conversationId: string | null;
  open: (namespace: string, name: string) => void;
}): Promise<void> {
  const { namespace, name, action, fromWorkspace, conversationId, open } = opts;
  const target = workspaceKeyOf(namespace, name);
  if (
    action?.kind === "workspace_written" &&
    action.created === true &&
    conversationId &&
    target !== fromWorkspace
  ) {
    try {
      await moveConversation(fromWorkspace, target, conversationId);
    } catch {
      // 비치명 — 대화는 원 캔버스에 남고, 열기는 계속된다
    }
  }
  open(namespace, name);
}

export async function restartBackend(): Promise<{ ok: boolean; auto_reload: boolean }> {
  const res = await fetch(`${API_BASE}/system/restart`, { method: "POST" });
  if (!res.ok) throw new Error(`재시작 요청 실패: HTTP ${res.status}`);
  return (await res.json()) as { ok: boolean; auto_reload: boolean };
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
  /** 이번 프로세스에서 실제 인증 실패(401)를 겪었는가 — 백엔드 AuthFailureMemo.
   *  `logged_in: true`인데 액세스 토큰만 만료된 상태를 `auth status`로는 알 수
   *  없다. 겪은 실패를 기억한 이 비트가 그 구멍을 메운다(감사 우려 2).
   *  옛 서버는 이 필드를 안 보낸다 — undefined는 "모름"이라 차단하지 않는다. */
  auth_failed?: boolean;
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

/** 폴백 판정용 마커 — **기계가 뱉은 인증 실패 문구**의 모양만 남겼다.
 *
 *  이전 목록은 `"401"`·`"authentication"` 같은 조각을 포함해서, 인증과 무관한
 *  백엔드 오류 메시지에 401이 섞이기만 해도 "Claude 연결이 끊긴 것 같아요"로
 *  오안내했다(감사 우려 5). 지금은 백엔드가 `code: "auth_expired"`를 실어
 *  보내므로 이 경로는 **그 코드를 모르는 옛 서버 호환용**일 뿐이다 —
 *  좁혀도 잃는 것이 없고, 넓으면 오안내만 남는다. */
const AUTH_ERROR_MARKERS = [
  "failed to authenticate",
  "api error: 401",
  "not logged in",
  "invalid bearer token",
  "authentication_error",
  "oauth token has expired",
  "oauth access token has expired",
  "please run /login",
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
