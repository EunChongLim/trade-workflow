/** 이슈 05 — 재실행을 누르는 **순간** 이전 에러가 사라진다.
 *
 *  재현: 백테스트 실패 → 원인 수정 → [실행] 재클릭. 예전 onRun은 에러 초기화
 *  (setRunError(null))가 캐시 커버리지 점검 **네트워크 왕복 뒤**(setRunning
 *  직전)에 있어, 클릭~실행 시작 사이 창에서 옛 에러 배너가 그대로 남았다 —
 *  "아직 실패 중인가?" 혼동의 재현 그 자체다. 여기서 고정하는 계약:
 *  - [실행] 클릭 즉시(커버리지 점검이 아직 pending이어도) 에러 배너가 없다.
 *  - 그 창에서 헤더가 "실행 준비 중…"을 보여준다 — 아무 표시 없는 공백 금지.
 *
 *  모킹 관례는 App.lab-tab.test.tsx를 본떴다.
 */

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";
import type { PipelineRunEvent } from "./types";

const captured: { onEvent?: (event: PipelineRunEvent) => void } = {};
let cacheCoverageImpl: () => Promise<unknown> = () => Promise.resolve(null);

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
}));
vi.mock("./ChatPanel", () => ({ ChatPanel: () => <div data-testid="chat-stub" /> }));
vi.mock("./api", () => ({
  getNodes: () =>
    Promise.resolve([
      {
        type: "universe",
        category: "source",
        display_name: "전체 시장",
        description: "",
        params_schema: { type: "object", properties: {} },
      },
    ]),
  getCacheCoverage: () => cacheCoverageImpl(),
  runPipelineStream: (
    _spec: unknown,
    _ws: string,
    onEvent: (event: PipelineRunEvent) => void,
  ) => {
    captured.onEvent = onEvent;
    return { cancel: () => {}, close: () => {} };
  },
  getAutotradeStatus: () =>
    Promise.resolve({
      active: false,
      stopped: false,
      stopped_reason: null,
      last_processed_trade_day: null,
      has_active_spec: false,
    }),
  listRunHistory: () => Promise.resolve([]),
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
vi.mock("./cockpit", async () => {
  const actual = await vi.importActual<typeof import("./cockpit")>("./cockpit");
  return {
    ...actual,
    getCockpitToday: () => getCockpitToday(),
    refreshCockpit: () => Promise.resolve(),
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

const DRAFT = {
  nodes: [
    {
      id: "universe-1",
      type: "swingNode",
      position: { x: 0, y: 0 },
      data: { label: "전체 시장", type: "universe", category: "source", params: {} },
    },
  ],
  edges: [],
};

async function renderOnCanvasTab() {
  const user = userEvent.setup();
  render(
    <AuthContext.Provider value={{ user: OWNER, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
  await user.click(await screen.findByRole("button", { name: "캔버스" }));
  await screen.findByRole("button", { name: "실행" });
  return user;
}

beforeEach(() => {
  captured.onEvent = undefined;
  cacheCoverageImpl = () => Promise.resolve(null);
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(DRAFT));
});

describe("이슈 05 — 재실행 시 이전 에러 즉시 초기화", () => {
  it("[실행] 재클릭 즉시(커버리지 점검 완료 전에) 에러 배너가 사라지고 '실행 준비 중'이 보인다", async () => {
    const user = await renderOnCanvasTab();

    // 1차 실행 → fatal로 실패 — 에러 배너가 뜬다.
    await user.click(screen.getByRole("button", { name: "실행" }));
    await waitFor(() => expect(captured.onEvent).toBeTruthy());
    act(() => {
      captured.onEvent!({ type: "fatal", message: "KIS 401 인증 실패" });
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("KIS 401 인증 실패");

    // 2차 실행 — 커버리지 점검이 영영 안 끝나는 상태로 재클릭한다.
    // 이 pending 창이 바로 버그의 재현 무대다.
    cacheCoverageImpl = () => new Promise(() => {});
    await user.click(screen.getByRole("button", { name: "실행" }));

    // 클릭 즉시: 옛 에러는 없고, 실행 준비 표시가 있다.
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("실행 준비 중…")).toBeInTheDocument();
  });

  it("실행이 정상 시작되면 준비 표시가 실행 표시로 넘어가고 에러는 계속 없다", async () => {
    const user = await renderOnCanvasTab();

    await user.click(screen.getByRole("button", { name: "실행" }));
    await waitFor(() => expect(captured.onEvent).toBeTruthy());
    act(() => {
      captured.onEvent!({ type: "fatal", message: "첫 실행 실패" });
    });
    await screen.findByRole("alert");

    // 2차 실행 — 이번엔 점검이 즉시 통과해 스트림까지 간다.
    captured.onEvent = undefined;
    await user.click(screen.getByRole("button", { name: "실행" }));
    await waitFor(() => expect(captured.onEvent).toBeTruthy());

    expect(screen.queryByRole("alert")).toBeNull();
    // 실행 중 전환 — 실행 버튼이 [중지]로 바뀐다(기존 계약 재확인).
    expect(screen.getByRole("button", { name: "중지" })).toBeInTheDocument();
  });
});
