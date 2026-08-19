/** 첫 화면 = 오늘의 상황판, 캔버스는 옆 탭 (PRD S2, 사용자 결정 2026-08-19).
 *
 *  여기서 못 박는 것 셋:
 *   1. 소유자가 앱을 열면 **상황판**이 떠 있다 (빈 캔버스가 아니다).
 *   2. **캔버스로 가는 길이 막히지 않는다** — 탭 한 번이면 라이브러리·파라미터·
 *      결과·AI 패널이 그대로 돌아오고, 돌아온 캔버스는 **다시 마운트되지
 *      않는다**(뷰포트·패널 상태 보존).
 *   3. 멤버에게는 상황판 탭이 **아예 없다** — 거래 평면이라 백엔드가 403을
 *      준다. 잿빛 탭은 "언젠가 열릴 것"을 암시하므로 자동매매 버튼과 같은
 *      규칙(마운트하지 않음)을 쓴다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";

let canvasMounts = 0;

vi.mock("./PipelineCanvas", async () => {
  const { useEffect } = await vi.importActual<typeof import("react")>("react");
  return {
    // **마운트 횟수**를 센다(리렌더가 아니라) — 숨김과 언마운트를 가르는 자리.
    PipelineCanvas: () => {
      useEffect(() => {
        canvasMounts += 1;
      }, []);
      return <div data-testid="canvas-stub" />;
    },
  };
});
vi.mock("./ChatPanel", () => ({ ChatPanel: () => <div data-testid="chat-stub" /> }));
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
}));
// 상황판은 저장된 스냅샷 하나만 읽는다 — 이 테스트에서는 실패 응답으로 둔다.
// (섹션 렌더는 CockpitView.test.tsx의 몫이고, 여기 관심사는 **어느 화면이
//  떠 있는가**다.)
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
const MEMBER: AuthUser = { ...OWNER, id: "m", username: "m", role: "member" };

function renderAs(user: AuthUser) {
  canvasMounts = 0;
  return render(
    <AuthContext.Provider value={{ user, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
}

describe("소유자 — 앱을 열면 상황판", () => {
  it("첫 화면이 오늘의 상황판이다 (캔버스는 아직 없다)", async () => {
    renderAs(OWNER);
    expect(
      await screen.findByRole("heading", { name: "오늘의 상황판" }),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("canvas-stub")).toBeNull();
    expect(screen.getByRole("button", { name: "오늘" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("KIS 실호출(POST refresh)은 화면을 열었다고 나가지 않는다", async () => {
    renderAs(OWNER);
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    expect(refreshCockpit).not.toHaveBeenCalled();
  });

  it("상황판에서도 자동매매·실행이력·설정은 그대로 있다", async () => {
    renderAs(OWNER);
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    expect(screen.getByLabelText("자동매매")).toBeTruthy();
    expect(screen.getByLabelText("실행 이력 · 모니터")).toBeTruthy();
    expect(screen.getByLabelText("설정")).toBeTruthy();
  });

  it("캔버스에 매인 조작(실행·저장)은 캔버스 탭에서만 나온다", async () => {
    const user = userEvent.setup();
    renderAs(OWNER);
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    expect(screen.queryByRole("button", { name: "실행" })).toBeNull();
    expect(screen.queryByTitle(/워크스페이스/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    expect(screen.getByRole("button", { name: "실행" })).toBeTruthy();
  });
});

describe("캔버스로 가는 길이 막히지 않는다", () => {
  it("캔버스 탭을 누르면 캔버스·라이브러리·파라미터·AI 버튼이 돌아온다", async () => {
    const user = userEvent.setup();
    renderAs(OWNER);
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await waitFor(() => expect(screen.getByTestId("canvas-stub")).toBeTruthy());
    expect(screen.getByRole("heading", { name: "노드 라이브러리" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "파라미터" })).toBeTruthy();
    expect(screen.getByLabelText("AI 조수")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "오늘의 상황판" })).toBeNull();
  });

  it("탭을 오가도 캔버스를 다시 마운트하지 않는다 (뷰포트 보존)", async () => {
    const user = userEvent.setup();
    renderAs(OWNER);
    await screen.findByRole("heading", { name: "오늘의 상황판" });

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    await waitFor(() => expect(screen.getByTestId("canvas-stub")).toBeTruthy());
    const mountsAfterFirstVisit = canvasMounts;

    await user.click(screen.getByRole("button", { name: "오늘" }));
    await screen.findByRole("heading", { name: "오늘의 상황판" });
    // 언마운트가 아니라 숨김이다 — DOM에는 남고 display만 꺼진다.
    const canvas = screen.getByTestId("canvas-stub").closest("main");
    expect(canvas?.className).toContain("hiddenArea");

    await user.click(screen.getByRole("button", { name: "캔버스" }));
    expect(canvasMounts).toBe(mountsAfterFirstVisit);
  });
});

describe("멤버 — 상황판 탭이 없다", () => {
  it("탭 없이 캔버스가 첫 화면이고, 상황판을 조회하지도 않는다", async () => {
    getCockpitToday.mockClear();
    renderAs(MEMBER);
    await waitFor(() => expect(screen.getByTestId("canvas-stub")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "오늘" })).toBeNull();
    expect(screen.queryByRole("button", { name: "캔버스" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "오늘의 상황판" })).toBeNull();
    // 403이 뻔한 요청을 보내지 않는다 — 화면에 없는 것은 부르지도 않는다.
    expect(getCockpitToday).not.toHaveBeenCalled();
  });
});
