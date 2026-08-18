import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AuthError,
  bootstrapOwner,
  getAuthState,
  login,
  logout,
  notifyUnauthorized,
  UNAUTHORIZED_EVENT,
} from "./auth";

function mockFetch(impl: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const spy = vi.fn(impl as unknown as typeof fetch);
  globalThis.fetch = spy as unknown as typeof fetch;
  return spy;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("auth 클라이언트", () => {
  it("상태를 그대로 통과시킨다", async () => {
    mockFetch(() =>
      json({
        bootstrap_required: true,
        authenticated: false,
        user: null,
        locked_reason: null,
      }),
    );
    const state = await getAuthState();
    expect(state.bootstrap_required).toBe(true);
    expect(state.authenticated).toBe(false);
  });

  it("로그인은 자격을 본문으로 POST하고 사용자만 돌려받는다", async () => {
    const spy = mockFetch(() => json({ id: "owner", username: "owner", role: "owner" }));
    const user = await login("owner", "hunter2!!");
    expect(user.role).toBe("owner");
    const [url, init] = spy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      username: "owner",
      password: "hunter2!!",
    });
  });

  it("토큰을 저장하지 않는다 — 세션은 HttpOnly 쿠키가 전부다", async () => {
    mockFetch(() => json({ id: "owner", username: "owner", role: "owner" }));
    await login("owner", "hunter2!!");
    // 모듈이 브라우저 저장소에 아무것도 남기지 않는다
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.cookie).toBe("");
  });

  it("서버 detail을 오류 메시지로 올린다", async () => {
    mockFetch(() => json({ detail: "사용자명 또는 비밀번호가 올바르지 않습니다." }, 401));
    await expect(login("owner", "nope")).rejects.toThrowError(AuthError);
    await expect(login("owner", "nope")).rejects.toThrow(
      "사용자명 또는 비밀번호가 올바르지 않습니다.",
    );
  });

  it("부트스트랩은 409를 그대로 올린다 (소유자 이미 존재)", async () => {
    mockFetch(() => json({ detail: "소유자 계정이 이미 존재합니다" }, 409));
    await expect(bootstrapOwner("x", "y")).rejects.toMatchObject({ status: 409 });
  });

  it("로그아웃은 실패해도 예외를 올리지 않는다", async () => {
    mockFetch(() => Promise.reject(new Error("network")));
    await expect(logout()).resolves.toBeUndefined();
  });

  it("notifyUnauthorized가 전역 이벤트를 쏜다", () => {
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);
    notifyUnauthorized();
    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
  });
});
