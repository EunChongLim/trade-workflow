/** 이슈 06 — 백테스트 완료/실패 알림 토스트.
 *
 *  완료 피드백이 지금까지는 **보고 있는 화면 안**에만 있었다: 연구실의
 *  ActiveRunPanel(연구실 탭 한정), 캔버스의 결과 패널(캔버스 탭 한정).
 *  다른 탭에 가 있는 동안 끝난 백테스트는 아무도 알려주지 않았다.
 *  여기서 고정하는 계약:
 *  - AI 배경 런: 연구실 밖 탭에서 끝나면 토스트가 뜨고 [결과 열기]가 연구실로
 *    데려간다. 실패면 실패 토스트(role="alert").
 *  - 캔버스 런: 캔버스 밖 탭에서 done/fatal이 오면 같은 토스트. 캔버스 탭에서
 *    보고 있는 완료는 토스트를 띄우지 않는다(보이는 결과에 노이즈 금지).
 *
 *  모킹 관례는 App.lab-tab.test.tsx를 본떴다.
 */

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";
import type { ActiveRunSnapshot } from "./api";
import type { PipelineRunEvent } from "./types";

const capturedChat: {
  onBacktestStarted?: (info: { workspace: string | null }) => void;
} = {};
const capturedStream: { onEvent?: (event: PipelineRunEvent) => void } = {};
let activeRunImpl: () => Promise<ActiveRunSnapshot> = () =>
  Promise.resolve(EMPTY_SNAPSHOT);

const EMPTY_SNAPSHOT: ActiveRunSnapshot = {
  job_id: null,
  workspace: null,
  status: null,
  started_at: null,
  finished_at: null,
  progress: null,
  error: null,
  result: null,
};

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
}));
vi.mock("./ChatPanel", () => ({
  ChatPanel: (props: {
    onBacktestStarted?: (info: { workspace: string | null }) => void;
  }) => {
    capturedChat.onBacktestStarted = props.onBacktestStarted;
    return <div data-testid="chat-stub" />;
  },
}));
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
  getCacheCoverage: () => Promise.resolve(null),
  runPipelineStream: (
    _spec: unknown,
    _ws: string,
    onEvent: (event: PipelineRunEvent) => void,
  ) => {
    capturedStream.onEvent = onEvent;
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
  getActiveRun: () => activeRunImpl(),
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

const RUNNING: ActiveRunSnapshot = {
  ...EMPTY_SNAPSHOT,
  job_id: "job-1",
  workspace: "ai/exp-1",
  status: "running",
  started_at: 100,
};

const DONE: ActiveRunSnapshot = {
  ...EMPTY_SNAPSHOT,
  job_id: "job-1",
  workspace: "ai/exp-1",
  status: "done",
  started_at: 100,
  finished_at: 200,
  result: { run_id: "r1", experiment_index: 1, in_sample_repeat: 1 },
};

const FAILED: ActiveRunSnapshot = {
  ...EMPTY_SNAPSHOT,
  job_id: "job-1",
  workspace: "ai/exp-1",
  status: "error",
  started_at: 100,
  finished_at: 200,
  error: "NAVER 401 인증 실패",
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

function renderAsOwner() {
  return render(
    <AuthContext.Provider value={{ user: OWNER, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
}

beforeEach(() => {
  capturedChat.onBacktestStarted = undefined;
  capturedStream.onEvent = undefined;
  activeRunImpl = () => Promise.resolve(EMPTY_SNAPSHOT);
  localStorage.clear();
  sessionStorage.clear();
});

describe("이슈 06 — AI 배경 런의 완료/실패 토스트 (연구실 밖 탭)", () => {
  it("연구실 밖에서 끝난 배경 런은 완료 토스트를 띄우고 [결과 열기]가 연구실로 간다", async () => {
    const user = userEvent.setup();
    activeRunImpl = () => Promise.resolve(RUNNING);
    renderAsOwner();

    // 연구실에서 AI가 백테스트를 시작한다.
    await user.click(await screen.findByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });
    await waitFor(() => expect(capturedChat.onBacktestStarted).toBeTruthy());
    act(() => {
      capturedChat.onBacktestStarted!({ workspace: "user/x" });
    });

    // 오늘(조종석) 탭으로 떠난 사이 런이 끝난다.
    activeRunImpl = () => Promise.resolve(DONE);
    await user.click(screen.getByRole("button", { name: "오늘" }));

    expect(await screen.findByText(/백테스트 완료/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "결과 열기" }));
    expect(
      await screen.findByRole("region", { name: "연구실" }),
    ).toBeInTheDocument();
    // 토스트는 이동과 함께 닫힌다 — 연구실 ActiveRunPanel의 완료 문구와
    // 겹치지 않도록 토스트 고유의 [결과 열기] 버튼 부재로 확인한다.
    expect(screen.queryByRole("button", { name: "결과 열기" })).toBeNull();
  });

  it("배경 런 실패는 실패 토스트(role=alert)로 강조된다", async () => {
    const user = userEvent.setup();
    activeRunImpl = () => Promise.resolve(RUNNING);
    renderAsOwner();

    await user.click(await screen.findByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });
    await waitFor(() => expect(capturedChat.onBacktestStarted).toBeTruthy());
    act(() => {
      capturedChat.onBacktestStarted!({ workspace: "user/x" });
    });

    activeRunImpl = () => Promise.resolve(FAILED);
    await user.click(screen.getByRole("button", { name: "오늘" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("백테스트 실패");
    expect(alert).toHaveTextContent("NAVER 401 인증 실패");
  });
});

describe("이슈 06 — 캔버스 런의 완료 토스트", () => {
  it("캔버스 밖 탭에서 done이 오면 토스트가 뜨고 [결과 열기]가 캔버스로 간다", async () => {
    const user = userEvent.setup();
    localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(DRAFT));
    renderAsOwner();

    await user.click(await screen.findByRole("button", { name: "캔버스" }));
    await user.click(await screen.findByRole("button", { name: "실행" }));
    await waitFor(() => expect(capturedStream.onEvent).toBeTruthy());

    // 실행을 걸어 두고 오늘 탭으로 떠난다 — 그 사이 완료.
    await user.click(screen.getByRole("button", { name: "오늘" }));
    act(() => {
      capturedStream.onEvent!({
        type: "done",
        result: { node_results: {}, terminal_node_ids: [] },
      });
    });

    // 캔버스 런은 백테스트가 아닐 수도 있어(발굴 전용 등) "실행 완료"라고 말한다.
    expect(await screen.findByText(/실행 완료/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "결과 열기" }));
    expect(screen.getByRole("button", { name: "캔버스" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("캔버스 탭에서 지켜보는 완료는 토스트를 띄우지 않는다 — 보이는 결과에 노이즈 금지", async () => {
    const user = userEvent.setup();
    localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(DRAFT));
    renderAsOwner();

    await user.click(await screen.findByRole("button", { name: "캔버스" }));
    await user.click(await screen.findByRole("button", { name: "실행" }));
    await waitFor(() => expect(capturedStream.onEvent).toBeTruthy());

    act(() => {
      capturedStream.onEvent!({
        type: "done",
        result: { node_results: {}, terminal_node_ids: [] },
      });
    });

    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByText(/실행 완료/)).toBeNull();
  });

  it("캔버스 밖 탭에서 fatal이 오면 실패 토스트가 뜬다", async () => {
    const user = userEvent.setup();
    localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(DRAFT));
    renderAsOwner();

    await user.click(await screen.findByRole("button", { name: "캔버스" }));
    await user.click(await screen.findByRole("button", { name: "실행" }));
    await waitFor(() => expect(capturedStream.onEvent).toBeTruthy());

    await user.click(screen.getByRole("button", { name: "오늘" }));
    act(() => {
      capturedStream.onEvent!({ type: "fatal", message: "KIS 토큰 만료" });
    });

    // fatal은 (숨은) 캔버스 에러 배너도 role=alert로 만든다 — 토스트 쪽을
    // 문구로 골라 확인한다.
    const alerts = await screen.findAllByRole("alert");
    const toast = alerts.find((el) => el.textContent?.includes("실행 실패"));
    expect(toast).toBeTruthy();
    expect(toast).toHaveTextContent("KIS 토큰 만료");
  });
});
