/** 연구실 — 세 번째 탭 (Task 8). 여기서 못 박는 것 둘:
 *   1. 연구실 탭을 누르면 연구실이 보이고, 조종석(오늘의 상황판)은 숨는다.
 *   2. 연구실의 대화는 캔버스 탭과 **같은 캔버스 키 스레드**를 쓴다(R2) —
 *      ChatPanel에 같은 currentWorkspace가 전달된다.
 *
 *  App.cockpit-tab.test.tsx를 본떴다 — 같은 모킹 관례를 그대로 쓴다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";

const capturedChatWorkspaces: (string | undefined)[] = [];
let chatPanelMounts = 0;

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
}));
vi.mock("./ChatPanel", async () => {
  const { useEffect } = await vi.importActual<typeof import("react")>("react");
  return {
    // **마운트 횟수**를 센다(리렌더가 아니라) — 탭을 오가며 소켓을 다시
    // 여는지(=재마운트) 가르는 자리. App.cockpit-tab.test.tsx의 canvasMounts와
    // 같은 관례.
    ChatPanel: ({ currentWorkspace }: { currentWorkspace?: string }) => {
      capturedChatWorkspaces.push(currentWorkspace);
      useEffect(() => {
        chatPanelMounts += 1;
      }, []);
      return <div data-testid="chat-stub" />;
    },
  };
});
vi.mock("./api", () => ({
  getNodes: () => Promise.resolve([]),
  getCacheCoverage: () => Promise.resolve(null),
  runPipelineStream: () => ({ cancel: () => {} }),
  getAutotradeStatus: () =>
    Promise.resolve({
      active: false,
      stopped: false,
      stopped_reason: null,
      last_processed_trade_day: null,
      has_active_spec: false,
    }),
  listRunHistory: () => Promise.resolve([]),
  // 연구실 탭은 진입 즉시 GET /runs/active를 조회한다(showActiveRun) —
  // "한 번도 안 돔" 고정 shape을 그대로 준다(Task C1/C2, api/active_runs.py
  // _EMPTY와 동형).
  getActiveRun: () =>
    Promise.resolve({
      job_id: null,
      workspace: null,
      status: null,
      started_at: null,
      finished_at: null,
      progress: null,
      error: null,
      result: null,
    }),
  cancelActiveRun: () => Promise.resolve(false),
}));
const getCockpitToday = vi.fn(() => Promise.reject(new Error("HTTP 502")));
const refreshCockpit = vi.fn();
vi.mock("./cockpit", async () => {
  const actual = await vi.importActual<typeof import("./cockpit")>("./cockpit");
  return {
    ...actual,
    getCockpitToday: () => getCockpitToday(),
    refreshCockpit: () => refreshCockpit(),
  };
});
vi.mock("./workspaces", () => ({
  getWorkspace: () => Promise.resolve(null),
  listWorkspaces: () => Promise.resolve([]),
  nextAvailableName: (base: string) => base,
  putWorkspace: () => Promise.resolve(),
  subscribeWorkspaces: () => ({ close: () => {} }),
}));
vi.mock("./draft-mirror", () => ({
  getDraft: () => Promise.resolve(null),
  putDraft: () => Promise.resolve(),
  makeDebouncedDraftPush: () => Object.assign(() => {}, { cancel: () => {} }),
}));
vi.mock("./trade-monitor-state", () => ({
  EMPTY_SLOT: { partialTrades: {}, dailyNodeCounts: {}, lastRunAt: null },
  slotKey: (k: string) => k,
  loadSlot: () =>
    Promise.resolve({ partialTrades: {}, dailyNodeCounts: {}, lastRunAt: null }),
  persistSlot: () => {},
}));

const { default: App } = await import("./App");

const OWNER: AuthUser = {
  id: "owner",
  username: "owner",
  role: "owner",
  disabled: false,
  created_at: "2026-08-18T00:00:00Z",
};

function renderAsOwner() {
  capturedChatWorkspaces.length = 0;
  chatPanelMounts = 0;
  return render(
    <AuthContext.Provider value={{ user: OWNER, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
}

describe("연구실 탭", () => {
  it("연구실 탭을 누르면 연구실이 보이고 조종석은 숨는다", async () => {
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "연구실" }));

    expect(
      await screen.findByRole("region", { name: "연구실" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "오늘의 상황판" })).toBeNull();
    expect(screen.getByRole("button", { name: "연구실" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("연구실 → 오늘 탭을 오가면 연구실이 숨고 조종석이 돌아온다", async () => {
    // 캔버스와 같은 규칙(hide-not-unmount) — 언마운트하면 채팅 자리가
    // 사라져 ChatPanel이 다시 만들어지고 소켓이 끊긴다(리뷰 Critical).
    // 그래서 "사라진다"가 아니라 "숨는다"(hiddenArea 클래스)를 고정한다 —
    // App.cockpit-tab.test.tsx가 캔버스 숨김을 고정하는 것과 같은 관례.
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });

    await user.click(screen.getByRole("button", { name: "오늘" }));
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    const lab = screen.getByRole("region", { name: "연구실", hidden: true });
    // hiddenArea는 LabView 바깥의 App 소유 래퍼(.labArea)에 붙는다.
    expect(lab.parentElement?.className).toContain("hiddenArea");
  });

  it("연구실의 대화는 캔버스 탭과 같은 캔버스 키 스레드를 쓴다 (R2)", async () => {
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await waitFor(() => expect(screen.getByTestId("chat-stub")).toBeTruthy());
    const canvasThreadKey = capturedChatWorkspaces.at(-1);

    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });
    await waitFor(() =>
      expect(capturedChatWorkspaces.at(-1)).toBe(canvasThreadKey),
    );
  });

  it("ChatPanel은 세 탭을 오가도 정확히 한 번만 마운트된다 (리뷰 Critical)", async () => {
    // 탭마다 각자 조건부로 <ChatPanel/>을 두면 탭이 바뀔 때마다 언마운트+
    // 재마운트되어 /ws/chat 소켓이 끊긴다 — createPortal로 대상만 옮기면
    // 마운트 횟수는 처음 한 번에서 절대 늘지 않아야 한다.
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await waitFor(() => expect(screen.getByTestId("chat-stub")).toBeTruthy());
    expect(chatPanelMounts).toBe(1);

    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });
    expect(chatPanelMounts).toBe(1);

    await user.click(screen.getByRole("button", { name: "오늘" }));
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    expect(chatPanelMounts).toBe(1);

    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });
    expect(chatPanelMounts).toBe(1);

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await waitFor(() => expect(screen.getByTestId("chat-stub")).toBeTruthy());
    expect(chatPanelMounts).toBe(1);
  });
});
