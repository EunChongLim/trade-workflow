/** 헤더 사용자 칩 + 로그아웃 (이슈 13 E항). */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AuthContext, isOwner } from "./auth-context";
import { UserMenu } from "./UserMenu";
import type { AuthUser } from "./auth";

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

describe("isOwner — 소유자 전용 UI의 단일 판정점", () => {
  it("소유자만 true", () => {
    expect(isOwner(OWNER)).toBe(true);
    expect(isOwner(MEMBER)).toBe(false);
    expect(isOwner(null)).toBe(false);
  });
});
