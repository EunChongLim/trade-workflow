/** AuthGate — 잠김·부트스트랩·로그인·세션 만료 (이슈 13 E항). */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthGate } from "./AuthGate";
import { notifyUnauthorized, type AuthState } from "./auth";
import { UserMenu } from "./UserMenu";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const READY: AuthState = {
  bootstrap_required: false,
  authenticated: true,
  user: { id: "owner", username: "Owner", role: "owner", created_at: "", disabled: false },
  locked_reason: null,
};
const NEEDS_LOGIN: AuthState = {
  bootstrap_required: false,
  authenticated: false,
  user: null,
  locked_reason: null,
};
const NEEDS_BOOTSTRAP: AuthState = { ...NEEDS_LOGIN, bootstrap_required: true };

/** ``/auth/state``는 고정 응답, 나머지 경로는 라우터로. */
function withBackend(state: AuthState, routes: Record<string, () => Response> = {}) {
  const spy = vi.fn(((input: string) => {
    const url = String(input);
    if (url.endsWith("/auth/state")) return Promise.resolve(json(state));
    for (const [suffix, make] of Object.entries(routes)) {
      if (url.endsWith(suffix)) return Promise.resolve(make());
    }
    return Promise.resolve(json({ detail: "unexpected" }, 500));
  }) as unknown as typeof fetch);
  globalThis.fetch = spy as unknown as typeof fetch;
  return spy;
}

function Child() {
  return (
    <div data-testid="app">
      앱 본문
      <UserMenu />
    </div>
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("AuthGate", () => {
  it("로그인 상태면 앱을 그대로 렌더한다", async () => {
    withBackend(READY);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    expect(await screen.findByTestId("app")).toBeInTheDocument();
  });

  it("미로그인이면 앱을 아예 마운트하지 않는다", async () => {
    withBackend(NEEDS_LOGIN);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    expect(await screen.findByRole("heading", { name: "로그인" })).toBeInTheDocument();
    expect(screen.queryByTestId("app")).not.toBeInTheDocument();
  });

  it("소유자가 없으면 부트스트랩 화면을 보여 준다", async () => {
    withBackend(NEEDS_BOOTSTRAP);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    expect(await screen.findByRole("heading", { name: "소유자 계정 만들기" })).toBeInTheDocument();
    expect(screen.getByLabelText("비밀번호 확인")).toBeInTheDocument();
  });

  it("부트스트랩 성공 시 앱이 뜬다", async () => {
    withBackend(NEEDS_BOOTSTRAP, {
      "/auth/bootstrap": () => json({ id: "o", username: "o", role: "owner" }, 201),
    });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByRole("heading", { name: "소유자 계정 만들기" });
    await userEvent.type(screen.getByLabelText("사용자명"), "owner");
    await userEvent.type(screen.getByLabelText("비밀번호"), "hunter2!!");
    await userEvent.type(screen.getByLabelText("비밀번호 확인"), "hunter2!!");
    await userEvent.click(screen.getByRole("button", { name: "소유자 계정 만들기" }));
    expect(await screen.findByTestId("app")).toBeInTheDocument();
  });

  it("부트스트랩 비밀번호 확인 불일치는 서버에 가기 전에 막는다", async () => {
    const spy = withBackend(NEEDS_BOOTSTRAP);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByRole("heading", { name: "소유자 계정 만들기" });
    await userEvent.type(screen.getByLabelText("비밀번호"), "hunter2!!");
    await userEvent.type(screen.getByLabelText("비밀번호 확인"), "different");
    await userEvent.click(screen.getByRole("button", { name: "소유자 계정 만들기" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("일치하지 않습니다");
    expect(spy.mock.calls.some(([u]) => String(u).endsWith("/auth/bootstrap"))).toBe(false);
  });

  it("잘못된 자격은 서버 메시지를 보여 주고 앱을 열지 않는다", async () => {
    withBackend(NEEDS_LOGIN, {
      "/auth/login": () => json({ detail: "사용자명 또는 비밀번호가 올바르지 않습니다." }, 401),
    });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByRole("heading", { name: "로그인" });
    await userEvent.type(screen.getByLabelText("사용자명"), "owner");
    await userEvent.type(screen.getByLabelText("비밀번호"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "로그인" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("올바르지 않습니다");
    expect(screen.queryByTestId("app")).not.toBeInTheDocument();
  });

  it("저장소가 잠기면 사유를 보여 주고 로그인 폼을 내주지 않는다", async () => {
    withBackend({ ...NEEDS_LOGIN, locked_reason: "users.json을 읽을 수 없습니다." });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("users.json");
    expect(screen.queryByLabelText("비밀번호")).not.toBeInTheDocument();
  });

  it("세션 만료 시 앱을 언마운트하지 않고 오버레이만 덮는다 (캔버스 보존)", async () => {
    withBackend(READY);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    const app = await screen.findByTestId("app");
    notifyUnauthorized();

    const overlay = await screen.findByRole("dialog", { name: "다시 로그인" });
    expect(overlay).toBeInTheDocument();
    // 같은 DOM 노드가 그대로 살아 있다 = React가 언마운트하지 않았다
    expect(screen.getByTestId("app")).toBe(app);
  });

  it("재로그인하면 오버레이가 사라지고 작업이 그 자리에 남는다", async () => {
    // **같은 사용자**가 다시 로그인하는 경우다 — id가 READY와 같아야 한다.
    // 다른 id를 돌려주면 그건 "다른 사람이 로그인했다"는 뜻이고, 이슈 14 E항이
    // 요구하는 대로 앱이 리마운트된다(그 경로는 AuthGate.switch.test.tsx).
    withBackend(READY, {
      "/auth/login": () => json(READY.user),
    });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    const app = await screen.findByTestId("app");
    notifyUnauthorized();
    await screen.findByRole("dialog", { name: "다시 로그인" });

    await userEvent.type(screen.getByLabelText("사용자명"), "owner");
    await userEvent.type(screen.getByLabelText("비밀번호"), "hunter2!!");
    await userEvent.click(screen.getByRole("button", { name: "로그인" }));

    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "다시 로그인" })).not.toBeInTheDocument(),
    );
    expect(screen.getByTestId("app")).toBe(app);
  });

  it("localStorage draft를 건드리지 않는다", async () => {
    localStorage.setItem("swing-trader.draftCanvas", '{"nodes":[],"edges":[]}');
    withBackend(READY);
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByTestId("app");
    notifyUnauthorized();
    await screen.findByRole("dialog", { name: "다시 로그인" });
    expect(localStorage.getItem("swing-trader.draftCanvas")).toBe('{"nodes":[],"edges":[]}');
    localStorage.clear();
  });

  it("명시 로그아웃은 앱을 언마운트한다 (다음 사람에게 이전 캔버스가 비치면 안 된다)", async () => {
    withBackend(READY, { "/auth/logout": () => json({ ok: true }) });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByTestId("app");
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));

    await waitFor(() => expect(screen.queryByTestId("app")).not.toBeInTheDocument());
    // 반투명 오버레이가 아니라 전체 화면 로그인이어야 한다
    expect(screen.queryByRole("dialog", { name: "다시 로그인" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "로그인" })).toBeInTheDocument();
  });

  it("로그아웃 후 재로그인하면 앱이 다시 뜬다", async () => {
    withBackend(READY, {
      "/auth/logout": () => json({ ok: true }),
      "/auth/login": () => json({ id: "o", username: "o", role: "owner" }),
    });
    render(
      <AuthGate>
        <Child />
      </AuthGate>,
    );
    await screen.findByTestId("app");
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    await screen.findByRole("heading", { name: "로그인" });

    await userEvent.type(screen.getByLabelText("사용자명"), "owner");
    await userEvent.type(screen.getByLabelText("비밀번호"), "hunter2!!");
    await userEvent.click(screen.getByRole("button", { name: "로그인" }));
    expect(await screen.findByTestId("app")).toBeInTheDocument();
  });
});
