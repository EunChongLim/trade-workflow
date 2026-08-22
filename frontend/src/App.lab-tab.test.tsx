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

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
}));
vi.mock("./ChatPanel", () => ({
  ChatPanel: ({ currentWorkspace }: { currentWorkspace?: string }) => {
    capturedChatWorkspaces.push(currentWorkspace);
    return <div data-testid="chat-stub" />;
  },
}));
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
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });

    await user.click(screen.getByRole("button", { name: "오늘" }));
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    expect(screen.queryByRole("region", { name: "연구실" })).toBeNull();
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
});
