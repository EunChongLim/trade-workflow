/** 워크스페이스 삭제 어포던스 (감사 D2).
 *
 *  백엔드 DELETE와 `deleteWorkspace()`는 있었는데 **호출부가 0건**이었다 —
 *  앱 안에서 캔버스를 지울 방법이 없어 목록이 단조 증가만 했다. 여기서
 *  잠그는 것은 세 가지다: (1) 파괴 전 확인, (2) `claude/*` read-only 준수,
 *  (3) 무엇이 지워지는지 사용자에게 말해 주기.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { WorkspaceMenu, type WorkspaceRef } from "./WorkspaceMenu";

function renderMenu(currentWorkspace: WorkspaceRef | null) {
  const onDelete = vi.fn();
  render(
    <WorkspaceMenu
      currentWorkspace={currentWorkspace}
      onLoad={vi.fn()}
      onSave={vi.fn()}
      onDelete={onDelete}
    />,
  );
  return onDelete;
}

const deleteButton = () => screen.getByRole("button", { name: "워크스페이스 삭제" });

beforeEach(() => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify([]), {
      status: 200,
      headers: { "content-type": "application/json" },
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("WorkspaceMenu 삭제 — 어포던스가 존재한다", () => {
  it("열려 있는 user/* 캔버스는 삭제할 수 있다", async () => {
    renderMenu({ namespace: "user", name: "h1" });
    await waitFor(() => expect(deleteButton()).toBeEnabled());
  });

  it("드래프트에는 지울 것이 없다 — 비활성 + 사유 표시", () => {
    renderMenu(null);
    expect(deleteButton()).toBeDisabled();
    expect(deleteButton().title).toContain("드래프트");
  });

  it("claude/*는 read-only라 삭제 버튼이 비활성이다", () => {
    renderMenu({ namespace: "claude", name: "jeonhwang-v1" });
    expect(deleteButton()).toBeDisabled();
    expect(deleteButton().title).toContain("read-only");
  });
});

describe("WorkspaceMenu 삭제 — 확인 절차", () => {
  it("확인을 승인해야 onDelete가 불린다", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const onDelete = renderMenu({ namespace: "user", name: "h1" });
    await userEvent.click(deleteButton());
    expect(onDelete).toHaveBeenCalledWith({ namespace: "user", name: "h1" });

    const text = confirm.mock.calls[0][0] as string;
    // 무엇이 지워지고 무엇이 남는지, 그리고 화면이 비워진다는 사실까지 말한다.
    expect(text).toContain("user/h1");
    expect(text).toContain("되돌릴 수 없습니다");
    expect(text).toContain("노드·엣지");
    expect(text).toContain("남는 것");
    expect(text).toContain("화면의 캔버스도 함께 비워집니다");
  });

  it("확인을 취소하면 아무 일도 없다", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const onDelete = renderMenu({ namespace: "user", name: "h1" });
    await userEvent.click(deleteButton());
    expect(onDelete).not.toHaveBeenCalled();
  });
});
