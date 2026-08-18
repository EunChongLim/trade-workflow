/** 회귀 고정 — 드래프트 복원 시 엣지가 **첫 렌더부터** 캔버스에 전달된다.
 *
 *  버그: 엣지를 ``[]``로 시드하고 ``setTimeout(0)``에서 뒤늦게 복원하던 시절,
 *  캔버스는 한 번 엣지 없이 그려졌다가 한 틱 뒤에 선이 붙었다
 *  (.scratch/product-benchmark/issues/11). 첫 렌더 prop을 그대로 고정한다.
 *
 *  React Flow의 **렌더된 path**까지는 jsdom에서 검증할 수 없다 — 엣지 좌표는
 *  노드 DOM 실측(ResizeObserver + 레이아웃)에서 나오는데 jsdom에는 레이아웃이
 *  없다. 그래서 관측 지점을 ``PipelineCanvas`` prop으로 잡는다.
 */

import { render, waitFor } from "@testing-library/react";
import type { Edge, Node } from "@xyflow/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const canvasRenders: { nodes: Node[]; edges: Edge[] }[] = [];

vi.mock("./PipelineCanvas", () => ({
  PipelineCanvas: (props: { nodes: Node[]; edges: Edge[] }) => {
    canvasRenders.push({ nodes: props.nodes, edges: props.edges });
    return <div data-testid="canvas-stub" />;
  },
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

const DRAFT = {
  nodes: [
    {
      id: "universe-1",
      type: "swingNode",
      position: { x: 0, y: 0 },
      data: { label: "전체 시장", type: "universe", category: "source", params: {} },
    },
    {
      id: "liquidity_filter-1",
      type: "swingNode",
      position: { x: 240, y: 0 },
      data: {
        label: "유동성",
        type: "liquidity_filter",
        category: "filter",
        params: {},
      },
    },
  ],
  edges: [
    {
      id: "e-universe-1-liquidity_filter-1",
      source: "universe-1",
      target: "liquidity_filter-1",
    },
  ],
};

describe("드래프트 캔버스 복원", () => {
  beforeEach(() => {
    canvasRenders.length = 0;
    localStorage.clear();
  });

  it("엣지가 있는 드래프트를 첫 렌더부터 캔버스에 전달한다", async () => {
    localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(DRAFT));

    render(<App />);

    await waitFor(() => expect(canvasRenders.length).toBeGreaterThan(0));

    // 핵심: **첫** 렌더에 이미 엣지가 있다 (지연 복원 워크어라운드 재도입 방지).
    expect(canvasRenders[0].nodes.map((n) => n.id)).toEqual([
      "universe-1",
      "liquidity_filter-1",
    ]);
    expect(canvasRenders[0].edges).toEqual(DRAFT.edges);

    // 이후 렌더에서도 엣지가 사라지지 않는다.
    for (const r of canvasRenders) expect(r.edges).toHaveLength(1);
  });

  it("드래프트가 없으면 빈 캔버스로 시작한다", async () => {
    render(<App />);

    await waitFor(() => expect(canvasRenders.length).toBeGreaterThan(0));
    expect(canvasRenders[0].nodes).toEqual([]);
    expect(canvasRenders[0].edges).toEqual([]);
  });
});
