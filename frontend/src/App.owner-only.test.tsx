/** 헤더의 거래 평면 진입점은 소유자에게만 존재한다 (이슈 15 E항).
 *
 *  **숨김을 고른 근거**: 자동매매는 소유자의 증권 계좌를 무인으로 굴리는
 *  기능이고, 계좌는 `.env` 한 벌뿐이라 멤버에게 열릴 날이 오지 않는다. 잿빛
 *  버튼은 "언젠가 될지도"를 암시해 오히려 오해를 만든다. 반대로 `Trade` 노드의
 *  `mode` 선택지는 **비활성 + 사유**로 남긴다(trading-plane.test.tsx) — 그건
 *  캔버스에 이미 존재하는 노드라 "왜 안 도나"의 답이 필요하기 때문이다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: () => <div data-testid="canvas-stub" />,
}));
vi.mock("./ChatPanel", () => ({ ChatPanel: () => <div /> }));
vi.mock("./api", () => ({
  getNodes: () => Promise.resolve([]),
  getCacheCoverage: () => Promise.resolve(null),
  runPipelineStream: () => ({ cancel: () => {} }),
  // 헤더 자동매매 배지가 폴링한다 (감사 마찰 #6·#10). 거절로 두면 "연결 끊김"
  // 배지가 뜨므로, 이 파일의 관심사와 무관하게 조용한 기본값을 준다.
  getAutotradeStatus: () =>
    Promise.resolve({
      active: false,
      stopped: false,
      stopped_reason: null,
      last_processed_trade_day: null,
      has_active_spec: false,
    }),
}));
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
  render(
    <AuthContext.Provider value={{ user, onLogout: () => {} }}>
      <App />
    </AuthContext.Provider>,
  );
}

describe("자동매매 진입점", () => {
  it("소유자에게는 보인다", async () => {
    renderAs(OWNER);
    await waitFor(() => expect(screen.getByLabelText("자동매매")).toBeTruthy());
  });

  it("멤버에게는 아예 없다", async () => {
    renderAs(MEMBER);
    // 다른 헤더 버튼이 그려질 만큼 렌더가 진행된 뒤에 없음을 확인한다 —
    // "아직 안 그려진 것"을 "숨겨진 것"으로 오독하지 않도록.
    await waitFor(() =>
      expect(screen.getByLabelText("실행 이력 · 모니터")).toBeTruthy(),
    );
    expect(screen.queryByLabelText("자동매매")).toBeNull();
  });

  it("멤버에게도 실행 이력·모니터는 남는다 — 분석 평면이다", async () => {
    renderAs(MEMBER);
    await waitFor(() =>
      expect(screen.getByLabelText("실행 이력 · 모니터")).toBeTruthy(),
    );
  });
});
