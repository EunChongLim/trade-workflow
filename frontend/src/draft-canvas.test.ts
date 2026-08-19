import { afterEach, describe, expect, it, vi } from "vitest";
import type { Edge, Node } from "@xyflow/react";

import {
  clearDraftCanvas,
  loadDraftCanvas,
  loadSelectedWorkspace,
  makeDebouncedDraftPersist,
  persistDraftCanvas,
  persistSelectedWorkspace,
} from "./draft-canvas";

afterEach(() => {
  localStorage.clear();
});

describe("draft canvas persistence", () => {
  it("round-trips a graph including per-node params", () => {
    const nodes: Node[] = [
      {
        id: "custom_tickers_source-1",
        type: "custom_tickers_source",
        position: { x: 100, y: 200 },
        data: { params: { tickers: ["005930"] }, label: "사용자 정의 종목" },
      },
      {
        id: "trade-2",
        type: "trade",
        position: { x: 500, y: 200 },
        data: { params: { mode: "실테스트", max_positions: 1 } },
      },
    ];
    const edges: Edge[] = [
      { id: "e1", source: "custom_tickers_source-1", target: "trade-2" },
    ];

    persistDraftCanvas({ nodes, edges });
    const restored = loadDraftCanvas();

    expect(restored).toEqual({ nodes, edges });
  });

  it("returns null and clears the key when stored JSON is corrupt", () => {
    localStorage.setItem("swing-trader.draftCanvas", "{not valid json");

    const restored = loadDraftCanvas();

    expect(restored).toBeNull();
    expect(localStorage.getItem("swing-trader.draftCanvas")).toBeNull();
  });

  it("returns null when nothing was ever saved", () => {
    expect(loadDraftCanvas()).toBeNull();
  });

  it("persistDraftCanvas(null) clears any stored draft", () => {
    persistDraftCanvas({ nodes: [{ id: "a", position: { x: 0, y: 0 }, data: {} }], edges: [] });
    persistDraftCanvas(null);

    expect(loadDraftCanvas()).toBeNull();
  });

  it("round-trips an empty canvas as {nodes:[],edges:[]}, not null (cleared != never-saved)", () => {
    persistDraftCanvas({ nodes: [], edges: [] });

    expect(loadDraftCanvas()).toEqual({ nodes: [], edges: [] });
  });

  it("strips React Flow runtime internals, persisting only the semantic graph", () => {
    const nodes = [
      {
        id: "trade-2",
        type: "swingNode",
        position: { x: 572, y: 272 },
        data: { type: "trade", params: { mode: "백테스트" } },
        // React Flow가 런타임에 붙이는 필드들 — 영속하면 복원 시 핸들 재측정을
        // 막아 엣지가 안 그려진다. 영속 대상에서 제거되어야 한다.
        measured: { width: 151, height: 57 },
        selected: true,
        dragging: false,
        width: 151,
        height: 57,
        positionAbsolute: { x: 572, y: 272 },
      },
    ] as unknown as Node[];
    const edges = [
      { id: "e1", source: "a", target: "trade-2", selected: true },
    ] as unknown as Edge[];

    persistDraftCanvas({ nodes, edges });
    const restored = loadDraftCanvas();

    expect(restored).toEqual({
      nodes: [
        {
          id: "trade-2",
          type: "swingNode",
          position: { x: 572, y: 272 },
          data: { type: "trade", params: { mode: "백테스트" } },
        },
      ],
      edges: [{ id: "e1", source: "a", target: "trade-2" }],
    });
  });

  it("debounces rapid changes into a single write of the latest graph", () => {
    vi.useFakeTimers();
    try {
      const save = makeDebouncedDraftPersist(500);
      const mk = (id: string): { nodes: Node[]; edges: Edge[] } => ({
        nodes: [{ id, position: { x: 0, y: 0 }, data: {} }],
        edges: [],
      });

      save(mk("a"));
      save(mk("b"));
      save(mk("c"));

      // 디바운스 지연 경과 전엔 아직 쓰지 않음
      expect(loadDraftCanvas()).toBeNull();

      vi.advanceTimersByTime(500);

      // 마지막 그래프 1건만 기록
      expect(loadDraftCanvas()).toEqual(mk("c"));
    } finally {
      vi.useRealTimers();
    }
  });
});

// ── 열려 있던 워크스페이스 선택 (감사 F-7) ─────────────────────────────────
//
// 캔버스 내용은 새로고침을 넘어 살아남는데 "이게 어느 캔버스인가"는 메모리에만
// 있어서, 저장해 둔 캔버스가 `— 드래프트 (저장 안 됨)`으로 보였다.

const SELECTED_KEY = "swing-trader.selectedWorkspace";

describe("selected workspace persistence", () => {
  it("user/* 선택은 새로고침을 넘어 살아남는다", () => {
    persistSelectedWorkspace({ namespace: "user", name: "h1" });
    expect(loadSelectedWorkspace()).toEqual({ namespace: "user", name: "h1" });
  });

  it("드래프트(null)는 기록을 지운다 — 남으면 빈 캔버스에 이름이 붙는다", () => {
    persistSelectedWorkspace({ namespace: "user", name: "h1" });
    persistSelectedWorkspace(null);
    expect(loadSelectedWorkspace()).toBeNull();
    expect(localStorage.getItem(SELECTED_KEY)).toBeNull();
  });

  it("claude/*는 기록하지 않는다 — 내용이 드래프트에 없어 라벨만 복원하면 거짓말", () => {
    // persistDraftCanvas는 claude/* 보기 중 skip된다(App). 그래서 새로고침 후
    // 화면에 뜨는 그래프는 claude/*의 것이 아니다 — 라벨만 되살리면 안 된다.
    persistSelectedWorkspace({ namespace: "claude", name: "jeonhwang-v1" });
    expect(loadSelectedWorkspace()).toBeNull();
  });

  it("claude/*로 전환하면 앞서 저장된 user/* 기록도 지운다", () => {
    persistSelectedWorkspace({ namespace: "user", name: "h1" });
    persistSelectedWorkspace({ namespace: "claude", name: "jeonhwang-v1" });
    expect(loadSelectedWorkspace()).toBeNull();
  });

  it("손상된 값은 없는 것으로 본다", () => {
    localStorage.setItem(SELECTED_KEY, "{not json");
    expect(loadSelectedWorkspace()).toBeNull();
    localStorage.setItem(SELECTED_KEY, JSON.stringify({ namespace: "user" }));
    expect(loadSelectedWorkspace()).toBeNull();
    localStorage.setItem(SELECTED_KEY, JSON.stringify({ name: "h1" }));
    expect(loadSelectedWorkspace()).toBeNull();
  });

  it("캔버스 초기화는 라벨도 함께 지운다 — 빈 캔버스에 이름이 남으면 안 된다", () => {
    persistDraftCanvas({ nodes: [], edges: [] });
    persistSelectedWorkspace({ namespace: "user", name: "h1" });
    clearDraftCanvas();
    expect(loadDraftCanvas()).toBeNull();
    expect(loadSelectedWorkspace()).toBeNull();
  });
});
