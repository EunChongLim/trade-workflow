/** 캔버스 탭에서 진행 중이던 AI 턴이 연구실 탭으로 옮겨도 죽지 않는다
 *  (리뷰 Critical, .superpowers/sdd/2026-08-22-ai-lab task-8 fix round 1).
 *
 *  `/ws/chat`은 연결 하나당 턴 하나를 스트리밍한다(브로드캐스트 아님 —
 *  backend/src/swing_trader/api/chat.py `_pump_turn`). 클라이언트가 소켓을
 *  닫으면 서버는 `WebSocketDisconnect`를 받아 세션 `finally`에서 진행 중이던
 *  턴을 취소한다. 그러니 탭 전환이 `ChatPanel`을 재마운트시키면(=새
 *  `connectChat` 호출) 진행 중이던 턴이 조용히 죽는다 — 정확히 백테스트를
 *  돌리는 동안 사용자가 거울(연구실)을 보러 갈 법한 그 조작이다.
 *
 *  이 테스트는 실제 `ChatPanel`(모킹 없음)을 렌더해 소켓 호출 횟수로
 *  재마운트 여부를 직접 확인한다 — `App.lab-tab.test.tsx`의 마운트-횟수
 *  테스트는 mock ChatPanel로 "몇 번 마운트되는가"를 보고, 이 테스트는 진짜
 *  ChatPanel로 "그 마운트가 실제로 소켓을 새로 여는가/닫는가"를 본다.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";
import type { ChatEvent } from "./chat";

// jsdom에는 scrollIntoView가 없다 — 패널의 자동 스크롤 effect가 죽지 않게 shim.
Element.prototype.scrollIntoView = function scrollIntoView() {};

const closeSpy = vi.fn();
const sendSpy = vi.fn();
const connectChatSpy = vi.fn(
  (_onEvent: (e: ChatEvent) => void, onStatus: (ok: boolean) => void) => {
    // 실제 소켓의 onopen과 같은 타이밍 — 연결 성공을 곧바로 알린다.
    queueMicrotask(() => onStatus(true));
    return {
      send: sendSpy,
      cancel: () => {},
      reconnectNow: () => {},
      close: closeSpy,
    };
  },
);

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () =>
      Promise.resolve({
        connected: true,
        detail: "로그인됨",
        token_saved: true,
        logged_in: true,
        verified: true,
        account: null,
        console_supported: true,
      }),
    getChatHistory: () => Promise.resolve([]),
    listConversations: () =>
      Promise.resolve({ active: null, conversations: [] }),
    createConversation: () => Promise.resolve({ id: "c1" }),
    selectConversation: () => Promise.resolve({ id: "c1" }),
    deleteConversation: () => Promise.resolve(),
    restoreSnapshot: () => Promise.resolve(true),
    connectChat: (
      onEvent: (e: ChatEvent) => void,
      onStatus: (ok: boolean) => void,
    ) => connectChatSpy(onEvent, onStatus),
  };
});
vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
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

function renderAsOwner() {
  return render(
    <AuthContext.Provider value={{ user: OWNER, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
}

describe("캔버스→연구실 탭 전환과 진행 중인 AI 턴", () => {
  beforeEach(() => {
    closeSpy.mockClear();
    sendSpy.mockClear();
    connectChatSpy.mockClear();
  });

  it("턴이 진행 중인 채로 연구실로 옮겨도 소켓을 닫거나 다시 열지 않는다", async () => {
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    const input = await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(connectChatSpy).toHaveBeenCalledTimes(1));

    // 턴 시작 — 실제로 메시지를 보내 진행 중인 턴을 재현한다.
    await user.type(input, "이 워크플로우 백테스트 돌려줘");
    await user.click(screen.getByRole("button", { name: "전송" }));
    await waitFor(() => expect(sendSpy).toHaveBeenCalledTimes(1));

    // 턴이 진행 중인 채로 연구실로 이동 — 리뷰가 지적한 바로 그 조작.
    await user.click(screen.getByRole("button", { name: "연구실" }));
    await screen.findByRole("region", { name: "연구실" });

    // 소켓을 닫지 않았고(=진행 중이던 턴이 안 죽었고), 새로 열지도 않았다
    // (=재마운트가 없었다) — 리뷰가 요구한 두 증거.
    expect(closeSpy).not.toHaveBeenCalled();
    expect(connectChatSpy).toHaveBeenCalledTimes(1);

    // 같은 컴포넌트 인스턴스가 자리만 옮겨 왔을 뿐 여전히 살아 있다.
    expect(
      screen.getByPlaceholderText(/메시지를 입력하세요/),
    ).toBeInTheDocument();
  });

  it("chatOpen이 꺼진 채 연구실에서 시작한 턴이 캔버스로 옮겨도 살아남는다 (fix round 2)", async () => {
    // 리뷰가 지목한 재발 경로: 캔버스에서 🤖 AI로 패널을 접고(chatOpen=false)
    // → 연구실(여기는 tab==="lab"이라 접힘과 무관하게 항상 보인다) → 백테스트
    // 요청(턴 시작) → 캔버스로 복귀. 이 시점엔 tab도 "lab"이 아니고 chatOpen도
    // false라, 마운트 조건이 `(tab==="lab" || chatOpen)`이면 여기서 죽는다.
    const user = userEvent.setup();
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await screen.findByPlaceholderText(/메시지를 입력하세요/);
    // 패널을 접는다(chatOpen=false) — jsdom은 실제 CSS를 계산하지 않으므로
    // 여기서 "안 보인다"를 값으로 확인하지는 않는다(App.lab-tab.test.tsx의
    // hiddenArea 클래스 확인 관례와 동일한 제약). 이 클릭의 목적은 오직
    // chatOpen을 false로 만드는 것.
    await user.click(screen.getByRole("button", { name: "AI 조수" }));

    await user.click(screen.getByRole("button", { name: "연구실" }));
    const input = await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(connectChatSpy).toHaveBeenCalledTimes(1));

    await user.type(input, "이 워크플로우 백테스트 돌려줘");
    await user.click(screen.getByRole("button", { name: "전송" }));
    await waitFor(() => expect(sendSpy).toHaveBeenCalledTimes(1));

    // chatOpen은 여전히 false다 — 연구실을 떠나는 이 조작이 사고 지점.
    // (canvas-stub은 연구실의 그래프 거울도 같은 testid를 쓰므로 여기서는
    // 캔버스 탭 전용 UI인 "노드 라이브러리"로 확인한다.)
    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await screen.findByRole("heading", { name: "노드 라이브러리" });

    expect(closeSpy).not.toHaveBeenCalled();
    expect(connectChatSpy).toHaveBeenCalledTimes(1);
  });

  it("오늘 탭에 머무는 동안은 /ws/chat 소켓을 열지 않는다 (리뷰 Minor)", async () => {
    // chatOpen 기본값은 true라, 마운트가 chatOpen만 봤다면(또는 chatOpen까지
    // 섞어 봤다면) 캔버스·연구실을 한 번도 안 가 본 오늘 탭에서도 소켓이
    // 열린다 — 원하지도 않은 채팅 인프라가 앱 구동과 동시에 뜨는 것.
    // 마운트는 오직 chatInfraMounted(캔버스·연구실을 실제로 방문)만 봐야
    // 이 소켓이 늦게 열린다.
    renderAsOwner();
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    // 조회·렌더가 안정될 시간을 준다 — 여기서도 안 불렸어야 진짜다.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(connectChatSpy).not.toHaveBeenCalled();
  });
});
