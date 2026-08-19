/** 워크스페이스 메뉴의 **실패**와 **없음** 구분 (감사 F-9 · F-7 후속).
 *
 *  드롭다운이 비어 보이는 것은 두 가지를 뜻할 수 있다: 정말 저장한 게 없거나,
 *  조회가 실패했거나. 예전에는 실패가 `⚠` 한 글자(툴팁)로만 표시돼 둘을 가릴
 *  수 없었다 — 이 앱의 다른 화면(자동매매 모달·헤더 배지)이 이미 지키는
 *  규칙을 여기만 어기고 있었다.
 *
 *  덧붙여 F-7의 다른 얼굴 하나: 열려 있는 캔버스가 목록에 없으면 `<select>`는
 *  아무 option과도 맞지 않아 **첫 항목(드래프트)을 표시**한다 — 저장된 캔버스를
 *  열어 둔 채로 "드래프트"라고 쓰여 있는 그 화면이다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { WorkspaceMenu, type WorkspaceRef } from "./WorkspaceMenu";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

function renderMenu(currentWorkspace: WorkspaceRef | null) {
  render(
    <WorkspaceMenu
      currentWorkspace={currentWorkspace}
      onLoad={vi.fn()}
      onSave={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("WorkspaceMenu — 목록 조회 실패를 문장으로 말한다", () => {
  it("무엇이 왜 실패했는지 + 비어 보이는 것이 '없음'이 아님을 알린다", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(new Response("boom", { status: 502 })),
    );
    renderMenu(null);

    // 헤더에 보이는 문장 — 무엇이 실패했고 원인이 무엇인지
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("목록 조회 실패");
    expect(alert.textContent).toContain("HTTP 502"); // 원인이 화면에 남는다
    // 전문(헤더 한 줄에 다 못 넣는 부분)은 title로
    expect(alert.getAttribute("title")).toContain("없다"); 

    // 그리고 잘못 읽히는 바로 그 자리(빈 드롭다운) 안에도 사실을 둔다
    expect(
      screen.getByRole("option", { name: /비어 있다는 뜻이 아닙니다/ }),
    ).toBeTruthy();
  });

  it("[다시 시도]로 사용자가 직접 재조회할 수 있고, 성공하면 안내가 사라진다", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(() =>
        Promise.resolve(new Response("boom", { status: 502 })),
      );
    renderMenu(null);
    await screen.findByRole("alert");

    const callsBefore = fetchSpy.mock.calls.length;
    fetchSpy.mockImplementation(() => Promise.resolve(jsonResponse([])));
    await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));

    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(fetchSpy.mock.calls.length).toBeGreaterThan(callsBefore);
  });

  it("성공했는데 목록이 비면 경고를 띄우지 않는다 (없음은 실패가 아니다)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse([])),
    );
    renderMenu(null);

    await waitFor(() =>
      expect(screen.getByRole("combobox")).toHaveProperty("value", ""),
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("WorkspaceMenu — 열려 있는 캔버스가 목록에 없을 때", () => {
  it("드래프트로 위장하지 않고 그 사실을 적은 항목을 만든다", async () => {
    // 새로고침 복원 직후·다른 곳에서 삭제됨: 목록에는 없지만 열려는 있다.
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse([])),
    );
    renderMenu({ namespace: "user", name: "h1" });

    const select = await screen.findByRole("combobox");
    await waitFor(() => expect(select).toHaveProperty("value", "user/h1"));
    expect(
      screen.getByRole("option", { name: /user\/h1 — 목록에 없음/ }),
    ).toBeTruthy();
  });

  it("목록에 있으면 가짜 항목을 만들지 않는다", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) =>
      Promise.resolve(
        jsonResponse(
          String(input).includes("prefix=user")
            ? [{ namespace: "user", name: "h1", label: null, description: null }]
            : [],
        ),
      ),
    );
    renderMenu({ namespace: "user", name: "h1" });

    const select = await screen.findByRole("combobox");
    await waitFor(() => expect(select).toHaveProperty("value", "user/h1"));
    expect(screen.queryByRole("option", { name: /목록에 없음/ })).toBeNull();
  });
});
