/** WS 핸드셰이크 거부 → 로그인 화면 (이슈 13, 보안 리뷰 지적 3).
 *
 *  라이브에서 게이트는 accept 전에 거부하므로 브라우저는 HTTP 403 핸드셰이크
 *  실패만 보고 close code는 1006이다. 그래서 코드가 아니라 "onopen 없이 닫혔다"로
 *  판정하고 인증 상태를 되묻는다 — 이 파일이 그 계약을 고정한다.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { UNAUTHORIZED_EVENT, type AuthState } from "./auth";
import { connectChat } from "./chat";
import { subscribeWorkspaces } from "./workspaces";

interface FakeSocket {
  onopen: (() => void) | null;
  onclose: ((e?: unknown) => void) | null;
  onerror: (() => void) | null;
  onmessage: ((e: { data: string }) => void) | null;
  readyState: number;
  send: () => void;
  close: () => void;
}

let sockets: FakeSocket[] = [];

function installFakeWebSocket() {
  sockets = [];
  class Fake {
    onopen: (() => void) | null = null;
    onclose: ((e?: unknown) => void) | null = null;
    onerror: (() => void) | null = null;
    onmessage: ((e: { data: string }) => void) | null = null;
    readyState = 0;
    send = vi.fn();
    close = vi.fn();
    constructor() {
      sockets.push(this as unknown as FakeSocket);
    }
  }
  globalThis.WebSocket = Fake as unknown as typeof WebSocket;
}

function mockAuthState(state: Partial<AuthState>) {
  const body: AuthState = {
    bootstrap_required: false,
    authenticated: false,
    user: null,
    locked_reason: null,
    ...state,
  };
  const spy = vi.fn(() =>
    Promise.resolve(
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    ),
  );
  globalThis.fetch = spy as unknown as typeof fetch;
  return spy;
}

/** fetch → Response.json() → then/finally 체인이 다 흐르도록 기다린다.
 *  Response 본문 읽기가 마이크로태스크만으로 끝나지 않아 타이머 틱이 필요하다. */
async function settle() {
  for (let i = 0; i < 5; i += 1) {
    await new Promise((r) => setTimeout(r, 0));
  }
}

beforeEach(() => {
  installFakeWebSocket();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("WS 핸드셰이크 거부", () => {
  it("채팅: onopen 없이 닫히고 미인증이면 로그인 이벤트를 쏜다", async () => {
    mockAuthState({ authenticated: false });
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);

    const sock = connectChat(() => {});
    sockets[0].onclose?.({ code: 1006 });
    await settle();

    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
    sock.close();
  });

  it("워크스페이스: 같은 계약", async () => {
    mockAuthState({ authenticated: false });
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);

    const sub = subscribeWorkspaces("user", () => {});
    sockets[0].onclose?.({ code: 1006 });
    await settle();

    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
    sub.close();
  });

  it("인증은 살아 있는데 끊긴 경우(서버 재기동)에는 로그인 화면을 띄우지 않는다", async () => {
    mockAuthState({ authenticated: true });
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);

    const sock = connectChat(() => {});
    sockets[0].onclose?.({ code: 1006 });
    await settle();

    expect(seen).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
    sock.close();
  });

  it("정상 연결 후 끊김은 인증을 되묻지 않는다 — 백오프 재연결에 맡긴다", async () => {
    const fetchSpy = mockAuthState({ authenticated: false });
    const sock = connectChat(() => {});
    sockets[0].onopen?.();
    sockets[0].onclose?.({ code: 1006 });
    await settle();

    expect(fetchSpy).not.toHaveBeenCalled();
    sock.close();
  });

  it("소켓이 여러 개여도 /auth/state는 한 번만 친다 (폭주 방지)", async () => {
    const fetchSpy = mockAuthState({ authenticated: false });
    const a = connectChat(() => {});
    const b = subscribeWorkspaces("user", () => {});
    const c = subscribeWorkspaces("claude", () => {});
    sockets.forEach((s) => s.onclose?.({ code: 1006 }));
    await settle();

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    a.close();
    b.close();
    c.close();
  });
});
