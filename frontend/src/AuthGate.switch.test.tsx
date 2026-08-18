/** 사용자 전환 시 화면·저장소가 섞이지 않는다 (이슈 14 E항).
 *
 *  이슈 13은 "세션이 끊겨도 캔버스를 잃지 않는다"를 지켰다. 이슈 14는 그 위에
 *  **"다른 사람이 로그인하면 남의 화면이 남지 않는다"** 를 얹는다. 두 요구는
 *  반대 방향이라 한쪽을 고치면 다른 쪽이 조용히 깨진다 — 그래서 같은 파일에서
 *  둘 다 검사한다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthGate } from "./AuthGate";
import { notifyUnauthorized, type AuthState, type AuthUser } from "./auth";
import { loadDraftCanvas, persistDraftCanvas } from "./draft-canvas";
import { UserMenu } from "./UserMenu";
import { scopedUser, setScopedUser } from "./user-scope";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const ALICE: AuthUser = {
  id: "alice", username: "Alice", role: "owner", created_at: "", disabled: false,
};
const BOB: AuthUser = {
  id: "bob", username: "Bob", role: "member", created_at: "", disabled: false,
};

const LOGGED_IN_AS_ALICE: AuthState = {
  bootstrap_required: false, authenticated: true, user: ALICE, locked_reason: null,
};

const GRAPH = {
  nodes: [{ id: "a", type: "t", position: { x: 0, y: 0 }, data: {} }],
  edges: [],
};

let loginAs: AuthUser = BOB;

function backend() {
  globalThis.fetch = vi.fn(((input: string) => {
    const url = String(input);
    if (url.endsWith("/auth/state")) return Promise.resolve(json(LOGGED_IN_AS_ALICE));
    if (url.endsWith("/auth/login")) return Promise.resolve(json(loginAs));
    if (url.endsWith("/auth/logout")) return Promise.resolve(json({ ok: true }));
    return Promise.resolve(json({ detail: "unexpected" }, 500));
  }) as unknown as typeof fetch) as unknown as typeof fetch;
}

/** 마운트될 때 그 시점의 스코프로 초안을 읽는 자식 — App의 축소판. */
function Child() {
  const draft = loadDraftCanvas();
  return (
    <div data-testid="app">
      <span data-testid="draft-nodes">{draft ? draft.nodes.length : "none"}</span>
      <span data-testid="scope">{scopedUser() ?? "none"}</span>
      <UserMenu />
    </div>
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  setScopedUser(null);
  loginAs = BOB;
  backend();
});

afterEach(() => {
  vi.restoreAllMocks();
});

async function loginAgain() {
  await userEvent.type(screen.getByLabelText("사용자명"), "someone");
  await userEvent.type(screen.getByLabelText("비밀번호"), "password-1234");
  await userEvent.click(screen.getByRole("button", { name: "로그인" }));
}

describe("사용자 전환", () => {
  it("로그인하면 저장소 스코프가 그 사용자로 심긴다", async () => {
    render(<AuthGate><Child /></AuthGate>);
    await screen.findByTestId("app");
    expect(screen.getByTestId("scope")).toHaveTextContent("alice");
  });

  it("Alice의 초안이 Bob에게 보이지 않는다", async () => {
    setScopedUser("alice");
    persistDraftCanvas(GRAPH as never);
    setScopedUser(null);

    render(<AuthGate><Child /></AuthGate>);
    await screen.findByTestId("app");
    expect(screen.getByTestId("draft-nodes")).toHaveTextContent("1");

    // 로그아웃 → 다른 사람(Bob)이 로그인
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    await screen.findByRole("button", { name: "로그인" });
    await loginAgain();

    await waitFor(() =>
      expect(screen.getByTestId("scope")).toHaveTextContent("bob"),
    );
    expect(screen.getByTestId("draft-nodes")).toHaveTextContent("none");
  });

  it("로그아웃하면 앱 화면이 사라진다 — 다음 사람에게 안 비친다", async () => {
    render(<AuthGate><Child /></AuthGate>);
    await screen.findByTestId("app");
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    await waitFor(() => expect(screen.queryByTestId("app")).toBeNull());
  });

  it("로그아웃은 떠나는 사용자의 초안을 지운다", async () => {
    setScopedUser("alice");
    persistDraftCanvas(GRAPH as never);
    setScopedUser(null);

    render(<AuthGate><Child /></AuthGate>);
    await screen.findByTestId("app");
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));

    await waitFor(() => {
      setScopedUser("alice");
      expect(loadDraftCanvas()).toBeNull();
    });
  });

  it("같은 사용자의 재로그인은 화면을 리마운트하지 않는다 (이슈 13 계약 유지)", async () => {
    setScopedUser("alice");
    persistDraftCanvas(GRAPH as never);
    setScopedUser(null);
    loginAs = ALICE;

    render(<AuthGate><Child /></AuthGate>);
    await screen.findByTestId("app");

    // 세션 만료(401) — 오버레이만 덮이고 앱은 살아 있어야 한다
    notifyUnauthorized();
    await screen.findByRole("dialog", { name: "다시 로그인" });
    expect(screen.getByTestId("app")).toBeInTheDocument();

    await loginAgain();
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "다시 로그인" })).toBeNull(),
    );
    expect(screen.getByTestId("draft-nodes")).toHaveTextContent("1");
  });
});
