/** 사용자 관리 모달 (감사 D3) — `/auth/users`를 curl 없이 쓸 수 있게 한 화면.
 *
 *  잠그는 것: 목록·추가·비활성/활성·삭제가 실제로 그 엔드포인트를 부르는가,
 *  백엔드의 마지막 소유자 보호가 **사람이 읽을 말로** 보이는가, 비밀번호가
 *  평문으로 노출되지 않는가, 그리고 기존 모달 규약(Esc 닫기)을 따르는가.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import { UsersModal } from "./UsersModal";
import type { AuthUser } from "./auth";

const OWNER: AuthUser = {
  id: "test",
  username: "test",
  role: "owner",
  created_at: "2026-08-01T00:00:00Z",
  disabled: false,
};
const MEMBER: AuthUser = {
  id: "mate",
  username: "mate",
  role: "member",
  created_at: "2026-08-02T00:00:00Z",
  disabled: false,
};

interface Call {
  url: string;
  method: string;
  body: unknown;
}

/** `/auth/users` 라우터 — 목록은 매번 최신 배열을 돌려준다. */
function mockApi(options: {
  users?: AuthUser[];
  fail?: { status: number; detail: string };
} = {}) {
  const calls: Call[] = [];
  const users = options.users ?? [OWNER, MEMBER];
  vi.spyOn(globalThis, "fetch").mockImplementation((async (
    input: RequestInfo | URL,
    init?: RequestInit,
  ) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({
      url,
      method,
      body: init?.body ? JSON.parse(init.body as string) : null,
    });
    if (method === "GET") {
      return new Response(JSON.stringify(users), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    if (options.fail) {
      return new Response(JSON.stringify({ detail: options.fail.detail }), {
        status: options.fail.status,
        headers: { "content-type": "application/json" },
      });
    }
    if (method === "DELETE") return new Response(null, { status: 204 });
    return new Response(JSON.stringify(MEMBER), {
      status: 201,
      headers: { "content-type": "application/json" },
    });
  }) as unknown as typeof fetch);
  return calls;
}

function renderModal(onClose = vi.fn()) {
  render(
    <AuthContext.Provider value={{ user: OWNER, onLogout: vi.fn() }}>
      <UsersModal open onClose={onClose} />
    </AuthContext.Provider>,
  );
  return onClose;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("UsersModal — 목록", () => {
  it("계정을 역할·상태와 함께 보여 준다", async () => {
    mockApi();
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    expect(screen.getByText("소유자")).toBeInTheDocument();
    expect(screen.getByText("멤버")).toBeInTheDocument();
    expect(screen.getAllByText("활성")).toHaveLength(2);
  });

  it("소유자 행에는 비활성화·삭제 버튼을 아예 두지 않는다 (백엔드가 영구 차단)", async () => {
    mockApi();
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    expect(screen.getByText("소유자 계정 — 비활성화·삭제 불가")).toBeInTheDocument();
    // 멤버 행 것 하나씩만 존재한다.
    expect(screen.getAllByRole("button", { name: "삭제" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "비활성화" })).toHaveLength(1);
  });

  it("비활성 계정은 상태와 조작 라벨이 뒤집힌다", async () => {
    mockApi({ users: [OWNER, { ...MEMBER, disabled: true }] });
    renderModal();
    await waitFor(() => expect(screen.getByText("비활성")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "활성화" })).toBeInTheDocument();
  });
});

describe("UsersModal — 멤버 추가", () => {
  it("사용자명·비밀번호를 POST하고, 비밀번호는 화면에 남기지 않는다", async () => {
    const calls = mockApi();
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());

    const password = screen.getByLabelText("새 멤버 비밀번호");
    expect(password).toHaveAttribute("type", "password"); // 평문 노출 금지

    await userEvent.type(screen.getByLabelText("새 멤버 사용자명"), "newbie");
    await userEvent.type(password, "hunter2!!");
    await userEvent.click(screen.getByRole("button", { name: "추가" }));

    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toBe("/api/auth/users");
    expect(post?.body).toEqual({ username: "newbie", password: "hunter2!!" });
    await waitFor(() => expect(password).toHaveValue(""));
    expect(screen.getByLabelText("새 멤버 사용자명")).toHaveValue("");
  });

  it("서버가 거절하면 그 문장을 그대로 보여 준다", async () => {
    mockApi({ fail: { status: 409, detail: "이미 사용 중인 사용자명입니다." } });
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    await userEvent.type(screen.getByLabelText("새 멤버 사용자명"), "mate");
    await userEvent.type(screen.getByLabelText("새 멤버 비밀번호"), "hunter2!!");
    await userEvent.click(screen.getByRole("button", { name: "추가" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("이미 사용 중인 사용자명입니다."),
    );
  });
});

describe("UsersModal — 비활성 / 삭제", () => {
  it("비활성화는 PATCH로 나간다", async () => {
    const calls = mockApi();
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "비활성화" }));
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.url).toBe("/api/auth/users/mate");
    expect(patch?.body).toEqual({ disabled: true });
  });

  it("삭제는 확인을 승인해야 나간다", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const calls = mockApi();
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    expect(confirm.mock.calls[0][0]).toContain("mate");

    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "DELETE")?.url).toBe("/api/auth/users/mate"),
    );
  });

  it("마지막 소유자 보호(409)는 사람이 읽을 말로 뜬다", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mockApi({ fail: { status: 409, detail: "소유자 계정은 삭제할 수 없습니다." } });
    renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("소유자 계정은 삭제할 수 없습니다."),
    );
  });
});

describe("UsersModal — 모달 규약", () => {
  it("Esc로 닫힌다", async () => {
    mockApi();
    const onClose = renderModal();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("dialog 역할과 이름을 갖는다", async () => {
    mockApi();
    renderModal();
    expect(screen.getByRole("dialog", { name: "사용자 관리" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("mate")).toBeInTheDocument());
  });

  it("닫혀 있으면 아무것도 그리지 않고 요청도 하지 않는다", () => {
    const calls = mockApi();
    render(
      <AuthContext.Provider value={{ user: OWNER, onLogout: vi.fn() }}>
        <UsersModal open={false} onClose={vi.fn()} />
      </AuthContext.Provider>,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });
});
