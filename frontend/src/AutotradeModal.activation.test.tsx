/**
 * 자동매매 모달 — 활성화 전 고지와 조기 차단 (감사 P0 #2 · P1 #9).
 *
 * 백엔드가 최종 방어선(422)이고 여기는 조기 안내다. 재는 것은 둘:
 *   - 활성화 버튼 옆에 "무인은 발굴 역할만 실행한다"가 **상시** 보인다.
 *   - 실행되지 않는 역할이 배선된 스펙은 PUT까지 가지 않는다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AutotradeModal } from "./AutotradeModal";
import type { PipelineSpec } from "./types";

const putActiveSpec = vi.fn(async (spec: PipelineSpec, canvasKey?: string) => ({
  node_count: spec.nodes.length,
  canvas_key: canvasKey ?? null,
}));

vi.mock("./api", () => ({
  getAutotradeStatus: async () => ({
    active: false,
    stopped: false,
    stopped_reason: null,
    has_active_spec: false,
    last_processed_trade_day: null,
  }),
  getActiveSpec: async () => null,
  getRecentOrders: async () => ({ items: [] }),
  getRecentFills: async () => ({ kis_connected: false, items: [] }),
  getPaperBalance: async () => ({ kis_connected: false, items: [] }),
  putActiveSpec: (spec: PipelineSpec, canvasKey?: string) =>
    putActiveSpec(spec, canvasKey),
  deleteActiveSpec: async () => ({}),
}));

const PAPER_TRADE = {
  id: "tr",
  type: "trade",
  params: { mode: "실테스트", max_positions: 1, stop_loss_pct: 0.05 },
};
const SOURCE = { id: "src", type: "custom_tickers_source", params: {} };

function renderModal(spec: PipelineSpec, canvasKey?: string) {
  render(
    <AutotradeModal
      open
      onClose={() => {}}
      buildActivationSpec={() => ({ spec })}
      canvasKey={canvasKey}
    />,
  );
}

beforeEach(() => {
  putActiveSpec.mockClear();
  // 활성화는 확인 대화상자를 탄다 (감사 마찰 #4). 여기서 재는 것은 조기
  // 차단이므로 확인은 통과시킨다 — 확인 자체는 resilience 테스트가 잰다.
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("AutotradeModal — 활성화 전 고지", () => {
  it("무인이 발굴 역할만 실행한다는 사실을 상시 보여 준다", async () => {
    renderModal({ nodes: [SOURCE, PAPER_TRADE], edges: [{ source: "src", target: "tr" }] });
    expect(await screen.findByText(/발굴 역할만/)).toBeTruthy();
  });

  it("실행되지 않는 역할이 배선된 스펙은 PUT까지 가지 않는다", async () => {
    renderModal({
      nodes: [
        SOURCE,
        { id: "wl", type: "watchlist_source", params: {} },
        PAPER_TRADE,
      ],
      edges: [
        { source: "src", target: "tr" },
        // 캔버스는 target_port를 싣지 않는다 — 역할 전용 노드가 단서다.
        { source: "wl", target: "tr" },
      ],
    });
    await screen.findByText(/발굴 역할만/);
    await userEvent.click(screen.getByRole("button", { name: /현재 캔버스 활성화/ }));

    await waitFor(() =>
      expect(screen.getByText(/조용히 무시됩니다/)).toBeTruthy(),
    );
    expect(putActiveSpec).not.toHaveBeenCalled();
  });

  it("발굴만 배선한 스펙은 그대로 활성화된다", async () => {
    renderModal({ nodes: [SOURCE, PAPER_TRADE], edges: [{ source: "src", target: "tr" }] });
    await screen.findByText(/발굴 역할만/);
    await userEvent.click(screen.getByRole("button", { name: /현재 캔버스 활성화/ }));

    await waitFor(() => expect(putActiveSpec).toHaveBeenCalledTimes(1));
  });
});

describe("AutotradeModal — 활성화한 전략의 이름", () => {
  const OK = { nodes: [SOURCE, PAPER_TRADE], edges: [{ source: "src", target: "tr" }] };

  it("캔버스 키를 함께 보낸다 — 폰 알림이 어느 전략인지 말할 수 있어야 한다", async () => {
    renderModal(OK, "user/jeonhwang-v1");
    await screen.findByText(/발굴 역할만/);
    await userEvent.click(screen.getByRole("button", { name: /현재 캔버스 활성화/ }));

    await waitFor(() =>
      expect(putActiveSpec).toHaveBeenCalledWith(OK, "user/jeonhwang-v1"),
    );
  });

  it("이름 없는 초안 캔버스는 이름 없이 보낸다 — 지어내지 않는다", async () => {
    renderModal(OK);
    await screen.findByText(/발굴 역할만/);
    await userEvent.click(screen.getByRole("button", { name: /현재 캔버스 활성화/ }));

    await waitFor(() => expect(putActiveSpec).toHaveBeenCalledWith(OK, undefined));
  });
});
