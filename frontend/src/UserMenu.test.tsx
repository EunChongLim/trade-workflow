/** 헤더 사용자 칩 + 로그아웃 (이슈 13 E항) + 본인 비밀번호 변경. */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext, isOwner } from "./auth-context";
import type { AuthUser } from "./auth";

const changeMyPassword = vi.fn();

vi.mock("./auth", async () => {
  const actual = await vi.importActual<typeof import("./auth")>("./auth");
  return {
    ...actual,
    changeMyPassword: (...args: unknown[]) => changeMyPassword(...args),
  };
});

const { UserMenu } = await import("./UserMenu");

const OWNER: AuthUser = {
  id: "eunchong",
  username: "Eunchong",
  role: "owner",
  created_at: "2026-08-18T00:00:00Z",
  disabled: false,
};
const MEMBER: AuthUser = { ...OWNER, id: "mate", username: "Mate", role: "member" };

function renderWith(user: AuthUser | null, onLogout = vi.fn()) {
  render(
    <AuthContext.Provider value={{ user, onLogout }}>
      <UserMenu />
    </AuthContext.Provider>,
  );
  return onLogout;
}

describe("UserMenu", () => {
  it("사용자명과 역할을 보여 준다", () => {
    renderWith(OWNER);
    expect(screen.getByText("Eunchong")).toBeInTheDocument();
    expect(screen.getByText("소유자")).toBeInTheDocument();
  });

  it("멤버는 멤버로 표시된다", () => {
    renderWith(MEMBER);
    expect(screen.getByText("멤버")).toBeInTheDocument();
  });

  it("로그아웃 버튼이 콜백을 부른다", async () => {
    const onLogout = renderWith(OWNER);
    await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it("사용자가 없으면 아무것도 그리지 않는다", () => {
    const { container } = render(
      <AuthContext.Provider value={{ user: null, onLogout: vi.fn() }}>
        <UserMenu />
      </AuthContext.Provider>,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("UserMenu — 본인 비밀번호 변경", () => {
  beforeEach(() => {
    changeMyPassword.mockReset();
  });

  async function openModal() {
    renderWith(OWNER);
    await userEvent.click(screen.getByRole("button", { name: "비밀번호 변경" }));
    return screen.getByRole("dialog", { name: "비밀번호 변경" });
  }

  it("버튼을 누르면 현재/새/확인 3필드 모달이 뜬다", async () => {
    await openModal();
    expect(screen.getByLabelText("현재 비밀번호")).toBeInTheDocument();
    expect(screen.getByLabelText("새 비밀번호")).toBeInTheDocument();
    expect(screen.getByLabelText("새 비밀번호 확인")).toBeInTheDocument();
  });

  it("새 비밀번호 확인이 다르면 제출하지 않고 안내한다", async () => {
    await openModal();
    await userEvent.type(screen.getByLabelText("현재 비밀번호"), "old-pass-1234");
    await userEvent.type(screen.getByLabelText("새 비밀번호"), "new-pass-5678");
    await userEvent.type(screen.getByLabelText("새 비밀번호 확인"), "typo-pass-5678");
    await userEvent.click(screen.getByRole("button", { name: "변경" }));

    expect(screen.getByText(/확인이 일치하지 않습니다/)).toBeInTheDocument();
    expect(changeMyPassword).not.toHaveBeenCalled();
  });

  it("제출하면 현재·새 비밀번호로 변경을 호출하고 성공을 알린다", async () => {
    changeMyPassword.mockResolvedValue(OWNER);
    await openModal();
    await userEvent.type(screen.getByLabelText("현재 비밀번호"), "old-pass-1234");
    await userEvent.type(screen.getByLabelText("새 비밀번호"), "new-pass-5678");
    await userEvent.type(screen.getByLabelText("새 비밀번호 확인"), "new-pass-5678");
    await userEvent.click(screen.getByRole("button", { name: "변경" }));

    await waitFor(() =>
      expect(changeMyPassword).toHaveBeenCalledWith("old-pass-1234", "new-pass-5678"),
    );
    // 성공 안내 — 다른 기기 세션이 로그아웃됐다는 사실까지 말한다(서버 계약).
    expect(await screen.findByText(/변경되었습니다/)).toBeInTheDocument();
    expect(screen.getByText(/다른 기기/)).toBeInTheDocument();
  });

  it("서버 거부(현재 비밀번호 오류 등)는 그 문구를 보여주고 모달을 유지한다", async () => {
    changeMyPassword.mockRejectedValue(new Error("현재 비밀번호가 올바르지 않습니다."));
    await openModal();
    await userEvent.type(screen.getByLabelText("현재 비밀번호"), "wrong-pass-999");
    await userEvent.type(screen.getByLabelText("새 비밀번호"), "new-pass-5678");
    await userEvent.type(screen.getByLabelText("새 비밀번호 확인"), "new-pass-5678");
    await userEvent.click(screen.getByRole("button", { name: "변경" }));

    expect(
      await screen.findByText("현재 비밀번호가 올바르지 않습니다."),
    ).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "비밀번호 변경" })).toBeInTheDocument();
  });
});

describe("isOwner — 소유자 전용 UI의 단일 판정점", () => {
  it("소유자만 true", () => {
    expect(isOwner(OWNER)).toBe(true);
    expect(isOwner(MEMBER)).toBe(false);
    expect(isOwner(null)).toBe(false);
  });
});
