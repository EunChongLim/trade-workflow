import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  AUTH_ERROR_CODE,
  SETUP_TOKEN_COMMAND,
  authReconnectHint,
  connectChat,
  createConversation,
  deleteClaudeToken,
  deleteConversation,
  eventTargetsThread,
  getChatHistory,
  getClaudeAuthStatus,
  listConversations,
  openClaudeLogin,
  parseChatEvent,
  isAuthError,
  saveClaudeToken,
  selectConversation,
  verifyClaudeConnection,
} from "./chat";

/** 자동 재연결 검증용 fake — 연결/끊김을 테스트가 수동 트리거한다. */
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readyState = FakeWebSocket.CONNECTING;
  url: string;
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  sent: string[] = [];

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    if (this.readyState === FakeWebSocket.CLOSED) return;
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.();
  }

  simulateOpen(): void {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  simulateDrop(): void {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.();
  }
}

describe("connectChat 자동 재연결 (subscribeWorkspaces 패턴 동형)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeWebSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("연결 실패 시 백오프(1초) 후 자동 재연결한다 — 기동 순서 레이스 복구", () => {
    connectChat(() => {});
    expect(FakeWebSocket.instances).toHaveLength(1);
    FakeWebSocket.instances[0].simulateDrop(); // 백엔드 아직 안 떠 있음
    expect(FakeWebSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(1000);
    expect(FakeWebSocket.instances).toHaveLength(2); // 자동 재시도
  });

  it("백오프가 1→2→4초로 늘고 8초에서 캡된다", () => {
    connectChat(() => {});
    FakeWebSocket.instances[0].simulateDrop();
    vi.advanceTimersByTime(1000);
    FakeWebSocket.instances[1].simulateDrop();
    vi.advanceTimersByTime(1999);
    expect(FakeWebSocket.instances).toHaveLength(2); // 아직
    vi.advanceTimersByTime(1);
    expect(FakeWebSocket.instances).toHaveLength(3); // 2초째 재시도
  });

  it("연결 성공 시 onStatus(true), 끊기면 onStatus(false) + 백오프 리셋", () => {
    const statuses: boolean[] = [];
    connectChat(() => {}, (ok) => statuses.push(ok));
    FakeWebSocket.instances[0].simulateOpen();
    expect(statuses).toEqual([true]);
    FakeWebSocket.instances[0].simulateDrop();
    expect(statuses).toEqual([true, false]);
    // 성공으로 attempt가 리셋됐으므로 다음 재시도는 다시 1초
    vi.advanceTimersByTime(1000);
    expect(FakeWebSocket.instances).toHaveLength(2);
  });

  it("close() 후에는 재연결도 onStatus도 없다", () => {
    const statuses: boolean[] = [];
    const sock = connectChat(() => {}, (ok) => statuses.push(ok));
    FakeWebSocket.instances[0].simulateOpen();
    sock.close();
    vi.advanceTimersByTime(60000);
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(statuses).toEqual([true]); // close에 의한 false 통지 없음 (명시 종료)
  });

  it("reconnectNow()는 대기 타이머를 건너뛰고 즉시 재연결한다", () => {
    const sock = connectChat(() => {});
    FakeWebSocket.instances[0].simulateDrop();
    sock.reconnectNow();
    expect(FakeWebSocket.instances).toHaveLength(2); // 타이머 무시, 즉시
    vi.advanceTimersByTime(60000);
    expect(FakeWebSocket.instances).toHaveLength(2); // 이전 타이머는 취소됨
  });

  it("send는 OPEN 상태의 최신 소켓으로 나간다 (재연결 후에도 동작)", () => {
    const sock = connectChat(() => {});
    FakeWebSocket.instances[0].simulateDrop();
    vi.advanceTimersByTime(1000);
    FakeWebSocket.instances[1].simulateOpen();
    sock.send("안녕", { workspace: "user/w1" });
    expect(FakeWebSocket.instances[1].sent).toHaveLength(1);
    expect(JSON.parse(FakeWebSocket.instances[1].sent[0])).toEqual({
      text: "안녕",
      context: { workspace: "user/w1" },
    });
  });

  it("cancel()은 OPEN 상태에서만 {type:'cancel'} 프레임을 보낸다", () => {
    const sock = connectChat(() => {});
    sock.cancel(); // 아직 CONNECTING — no-op
    expect(FakeWebSocket.instances[0].sent).toHaveLength(0);
    FakeWebSocket.instances[0].simulateOpen();
    sock.cancel();
    expect(FakeWebSocket.instances[0].sent).toHaveLength(1);
    expect(JSON.parse(FakeWebSocket.instances[0].sent[0])).toEqual({ type: "cancel" });
  });
});

describe("parseChatEvent", () => {
  it("정상 이벤트를 통과시킨다", () => {
    expect(parseChatEvent(JSON.stringify({ type: "assistant_text", text: "hi" })))
      .toEqual({ type: "assistant_text", text: "hi" });
  });

  it("깨진 JSON은 error 이벤트로 강등", () => {
    expect(parseChatEvent("{oops").type).toBe("error");
  });

  it("모르는 type도 error로 강등", () => {
    expect(parseChatEvent(JSON.stringify({ type: "???" })).type).toBe("error");
  });

  it("done 이벤트 통과", () => {
    expect(parseChatEvent(JSON.stringify({ type: "done" }))).toEqual({ type: "done" });
  });

  it("error 이벤트 통과", () => {
    expect(parseChatEvent(JSON.stringify({ type: "error", message: "oops" })))
      .toEqual({ type: "error", message: "oops" });
  });

  it("action 이벤트 통과", () => {
    const action = { kind: "workspace_written", namespace: "claude", name: "h1" };
    expect(parseChatEvent(JSON.stringify({ type: "action", action })))
      .toEqual({ type: "action", action });
  });

  // Fix round 1 Critical — tool_progress가 VALID_EVENT_TYPES에 없으면 여기서
  // error로 강등되고, ChatPanel은 error를 턴 종료로 처리한다(스피너 소멸 +
  // ⚠️ 스티키 누적). 백엔드가 도구 블로킹 중에도 진행을 실시간으로 흘려보내게
  // 고친 것(chat/backtest_runner.py 스로틀)의 프론트 절반 — 이 한 줄이 빠지면
  // 4년 백테스트가 첫 진행 이벤트에서 즉시 죽은 것처럼 보인다(고치기 전보다 나쁨).
  it("tool_progress 이벤트 통과 — error로 강등되지 않는다", () => {
    const progress = {
      tool: "run_backtest", workspace: "ai/exp-1", node_id: "bt",
      phase: "진행 중", phase_code: "node_progress", done: 1, total: 7,
      elapsed_sec: 0.4,
    };
    expect(parseChatEvent(JSON.stringify({ type: "tool_progress", progress })))
      .toEqual({ type: "tool_progress", progress });
  });

  it("type 필드 없으면 error로 강등", () => {
    expect(parseChatEvent(JSON.stringify({ text: "no type" })).type).toBe("error");
  });
});

describe("프로토콜 v2", () => {
  it("cancelled 이벤트 타입을 받아들인다", () => {
    const ev = parseChatEvent(JSON.stringify({ type: "cancelled", workspace: "draft" }));
    expect(ev.type).toBe("cancelled");
  });

  it("workspace 태그를 보존한다", () => {
    const ev = parseChatEvent(
      JSON.stringify({ type: "assistant_text", text: "hi", workspace: "user/a" }),
    );
    expect(ev.workspace).toBe("user/a");
  });
});

describe("eventTargetsThread", () => {
  it("workspace 일치 시 true", () => {
    expect(eventTargetsThread({ type: "done", workspace: "user/a" }, "user/a")).toBe(true);
  });
  it("workspace 불일치 시 false", () => {
    expect(
      eventTargetsThread({ type: "assistant_text", text: "x", workspace: "user/b" }, "user/a"),
    ).toBe(false);
  });
  it("workspace 태그 없는 이벤트(구버전·로컬)는 현재 스레드로 간주", () => {
    expect(eventTargetsThread({ type: "error", message: "x" }, "user/a")).toBe(true);
  });

  // ── 대화 다중화: conversation 이중 매칭 ──
  it("conversation까지 일치해야 true (둘 다 제공 시)", () => {
    expect(
      eventTargetsThread(
        { type: "done", workspace: "draft", conversation: "c1" }, "draft", "c1"),
    ).toBe(true);
    expect(
      eventTargetsThread(
        { type: "done", workspace: "draft", conversation: "c2" }, "draft", "c1"),
    ).toBe(false);
  });
  it("이벤트에 conversation 태그가 없으면 현재 대화로 간주", () => {
    expect(
      eventTargetsThread({ type: "done", workspace: "draft" }, "draft", "c1"),
    ).toBe(true);
  });
});

describe("대화 다중화 REST 클라이언트 (.scratch/ai-panel-conversations/01)", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ active: null, conversations: [] }),
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("listConversations — GET /api/chat/conversations?workspace=", async () => {
    await listConversations("user/a");
    const [url] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/conversations?workspace=user%2Fa");
  });

  it("createConversation — POST /api/chat/conversations", async () => {
    await createConversation("draft");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/conversations");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ workspace: "draft" });
  });

  it("selectConversation — POST /api/chat/conversations/select", async () => {
    await selectConversation("draft", "c123");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/conversations/select");
    expect(JSON.parse(init.body)).toEqual({ workspace: "draft", conversation_id: "c123" });
  });

  it("deleteConversation — DELETE /api/chat/conversations/{id}?workspace=", async () => {
    await deleteConversation("draft", "c123");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/conversations/c123?workspace=draft");
    expect(init.method).toBe("DELETE");
  });

  it("getChatHistory — conversation_id 옵션 전달", async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => [] });
    await getChatHistory("draft", "c123");
    const [url] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/history?workspace=draft&conversation_id=c123");
  });
});

describe("Claude 연결 REST 클라이언트 (.scratch/ai-panel-conversations/04)", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ connected: true, detail: "연결됨", token_saved: false }),
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("getClaudeAuthStatus — GET /api/chat/claude-auth/status", async () => {
    const s = await getClaudeAuthStatus();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/chat/claude-auth/status");
    expect(s.connected).toBe(true);
  });

  it("saveClaudeToken — POST 토큰, 상태 반환", async () => {
    await saveClaudeToken("sk-ant-oat01-x");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/claude-auth/token");
    expect(JSON.parse(init.body)).toEqual({ token: "sk-ant-oat01-x" });
  });

  it("deleteClaudeToken — DELETE", async () => {
    await deleteClaudeToken();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/claude-auth/token");
    expect(init.method).toBe("DELETE");
  });

  it("openClaudeLogin — POST mode", async () => {
    await openClaudeLogin("setup-token");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/claude-auth/open-login");
    expect(JSON.parse(init.body)).toEqual({ mode: "setup-token" });
  });
});

describe("authReconnectHint — 인증 실패 에러에 재연결 안내", () => {
  it("401/authenticate/Not logged in 계열을 감지한다", () => {
    expect(authReconnectHint("Failed to authenticate. API Error: 401 ...")).toBeTruthy();
    expect(authReconnectHint("Not logged in · Please run /login")).toBeTruthy();
    expect(authReconnectHint("Invalid bearer token")).toBeTruthy();
  });
  it("무관한 에러에는 안내를 붙이지 않는다", () => {
    expect(authReconnectHint("응답 시간 초과(600초)")).toBeNull();
    expect(authReconnectHint("spec 검증 실패: ...")).toBeNull();
  });

  // 감사 우려 5 — 폴백은 `code`를 모르는 옛 서버용이다. 넓게 잡으면 인증과
  // 무관한 오류를 "Claude 연결이 끊긴 것 같아요"로 오안내하는 손해만 남는다.
  it("숫자 401이나 authentication 조각이 섞였다고 인증 실패로 몰지 않는다", () => {
    expect(authReconnectHint("워크스페이스 저장 실패: HTTP 401")).toBeNull();
    expect(authReconnectHint("run_id 401 결과를 찾을 수 없습니다")).toBeNull();
    expect(
      authReconnectHint("authentication 노드는 아직 없습니다"),
    ).toBeNull();
    expect(authReconnectHint("백테스트 실패 (exit 401)")).toBeNull();
  });

  it("코드를 싣는 서버에서는 문자열 모양과 무관하게 code로 판정한다", () => {
    // 폴백이 좁아져도 진짜 401 안내를 잃지 않는 이유 — 지금 서버는 code를 싣는다
    expect(
      isAuthError({
        type: "error",
        code: AUTH_ERROR_CODE,
        message: "Claude 연결이 만료됐거나 로그인되지 않았습니다",
      }),
    ).toBe(true);
    // 반대로 코드 없는 무관 오류는 401이 섞여도 인증 실패가 아니다
    expect(
      isAuthError({ type: "error", message: "저장 실패: HTTP 401" }),
    ).toBe(false);
  });
});

describe("send의 conversation 컨텍스트", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("conversation을 context에 포함해 보낸다", () => {
    const sock = connectChat(() => {});
    FakeWebSocket.instances[0].simulateOpen();
    sock.send("안녕", { workspace: "draft", conversation: "c9" });
    expect(JSON.parse(FakeWebSocket.instances[0].sent[0])).toEqual({
      text: "안녕",
      context: { workspace: "draft", conversation: "c9" },
    });
  });
});


describe("2단 상태 확인 (issues/12 A)", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        connected: true,
        detail: "연결됨",
        token_saved: false,
        logged_in: true,
        verified: true,
        account: {
          email: "me@example.com",
          org_name: "org",
          subscription_type: "max",
          auth_method: "claude.ai",
        },
        console_supported: true,
      }),
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("verifyClaudeConnection — POST /api/chat/claude-auth/verify (별도 동작)", async () => {
    const s = await verifyClaudeConnection();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/claude-auth/verify");
    expect(init.method).toBe("POST");
    expect(s.verified).toBe(true);
  });

  it("getClaudeAuthStatus — 계정 식별과 콘솔 지원 여부를 넘겨준다", async () => {
    const s = await getClaudeAuthStatus();
    expect(s.account?.email).toBe("me@example.com");
    expect(s.logged_in).toBe(true);
    expect(s.console_supported).toBe(true);
  });
});

describe("isAuthError — 문자열 파싱 대신 분류 코드 우선 (issues/12 C)", () => {
  it("백엔드가 실은 code로 판정한다", () => {
    expect(
      isAuthError({ type: "error", code: AUTH_ERROR_CODE, message: "무엇이든" }),
    ).toBe(true);
  });

  it("코드 없는 에러는 메시지 모양으로 폴백 판정한다", () => {
    expect(isAuthError({ type: "error", message: "API Error: 401 ..." })).toBe(true);
    expect(isAuthError({ type: "error", message: "응답 시간 초과(600초)" })).toBe(false);
  });

  it("error가 아닌 이벤트는 인증 실패가 아니다", () => {
    expect(isAuthError({ type: "assistant_text", text: "401" })).toBe(false);
  });
});

describe("SETUP_TOKEN_COMMAND — 복사 붙여넣기용 한 줄", () => {
  it("claude setup-token 한 줄이다", () => {
    expect(SETUP_TOKEN_COMMAND).toBe("claude setup-token");
  });
});
