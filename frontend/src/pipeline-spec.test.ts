import { describe, expect, it } from "vitest";

import {
  buildPipelineSpec,
  computeCanvasPositions,
  pipelineSpecToCanvas,
} from "./pipeline-spec";
import type { NodeMeta, PipelineSpec } from "./types";

const META_SOURCE: NodeMeta = {
  type: "custom_tickers_source",
  category: "source",
  display_name: "사용자 정의 종목",
  description: "",
  params_schema: { type: "object", properties: {} },
};
const META_FILTER: NodeMeta = {
  type: "box_breakout_filter",
  category: "filter",
  display_name: "박스권 돌파",
  description: "",
  params_schema: { type: "object", properties: {} },
};

describe("pipelineSpecToCanvas", () => {
  it("converts a single-node spec to a canvas Node with library-resolved label/category", () => {
    const spec: PipelineSpec = {
      nodes: [
        {
          id: "n1",
          type: "custom_tickers_source",
          params: { tickers: ["005930"] },
        },
      ],
      edges: [],
    };

    const { nodes, edges } = pipelineSpecToCanvas(spec, [META_SOURCE]);

    expect(edges).toHaveLength(0);
    expect(nodes).toHaveLength(1);
    const n = nodes[0];
    expect(n.id).toBe("n1");
    expect(n.data).toMatchObject({
      type: "custom_tickers_source",
      label: "사용자 정의 종목",
      category: "source",
      params: { tickers: ["005930"] },
    });
    // position은 자동 부여 — 정확한 값은 implementation detail
    expect(n.position).toBeDefined();
    expect(typeof n.position.x).toBe("number");
    expect(typeof n.position.y).toBe("number");
  });

  it("places upstream nodes left of downstream nodes (topological depth)", () => {
    const spec: PipelineSpec = {
      nodes: [
        { id: "src", type: "custom_tickers_source", params: {} },
        {
          id: "flt",
          type: "box_breakout_filter",
          params: { box_period: 60 },
        },
      ],
      edges: [{ source: "src", target: "flt" }],
    };

    const { nodes, edges } = pipelineSpecToCanvas(spec, [
      META_SOURCE,
      META_FILTER,
    ]);

    expect(nodes).toHaveLength(2);
    expect(edges).toHaveLength(1);
    const src = nodes.find((n) => n.id === "src")!;
    const flt = nodes.find((n) => n.id === "flt")!;
    expect(src.position.x).toBeLessThan(flt.position.x);
    expect(edges[0].source).toBe("src");
    expect(edges[0].target).toBe("flt");
  });

  it("round-trips through buildPipelineSpec preserving id/type/params and topology", () => {
    const original: PipelineSpec = {
      nodes: [
        {
          id: "a",
          type: "custom_tickers_source",
          params: { tickers: ["005930"] },
        },
        {
          id: "b",
          type: "box_breakout_filter",
          params: { box_period: 60, breakout_pct: 5 },
        },
      ],
      edges: [{ source: "a", target: "b" }],
    };

    const { nodes, edges } = pipelineSpecToCanvas(original, [
      META_SOURCE,
      META_FILTER,
    ]);
    const rebuilt = buildPipelineSpec(nodes, edges);

    expect(rebuilt.nodes).toEqual([
      {
        id: "a",
        type: "custom_tickers_source",
        params: { tickers: ["005930"] },
      },
      {
        id: "b",
        type: "box_breakout_filter",
        params: { box_period: 60, breakout_pct: 5 },
      },
    ]);
    expect(rebuilt.edges).toEqual([{ source: "a", target: "b" }]);
  });
});

describe("computeCanvasPositions — 수동 정렬 버튼 재적용", () => {
  // 로드 시에만 돌던 grid 배치를 현재 캔버스에 재적용 (.scratch/streamsets-ux/issues/02)
  it("places downstream nodes to the right and stacks same-depth vertically", () => {
    const nodes = [
      { id: "s1", type: "swingNode", position: { x: 999, y: 999 }, data: { label: "s1", type: "t", category: "source", params: {} } },
      { id: "s2", type: "swingNode", position: { x: 999, y: 999 }, data: { label: "s2", type: "t", category: "source", params: {} } },
      { id: "f", type: "swingNode", position: { x: 0, y: 0 }, data: { label: "f", type: "t", category: "combine", params: {} } },
    ];
    const edges = [
      { id: "e1", source: "s1", target: "f" },
      { id: "e2", source: "s2", target: "f" },
    ];

    const pos = computeCanvasPositions(nodes as never[], edges as never[]);

    expect(pos.get("f")!.x).toBeGreaterThan(pos.get("s1")!.x);
    expect(pos.get("s1")!.x).toBe(pos.get("s2")!.x);
    expect(pos.get("s1")!.y).not.toBe(pos.get("s2")!.y);
  });
});

const META_TRADE: NodeMeta = {
  type: "trade",
  category: "meta",
  display_name: "Trade",
  description: "",
  params_schema: { type: "object", properties: {} },
};

describe("timeframe 왕복 (ADR 0013)", () => {
  it("timeframe 없는 옛 스펙은 'D'로 읽히고 재직렬화에 키가 없다 (바이트 동일)", () => {
    const legacy: PipelineSpec = {
      nodes: [{ id: "a", type: "custom_tickers_source", params: {} }],
      edges: [],
    };
    const { nodes, edges, timeframe } = pipelineSpecToCanvas(legacy, [
      META_SOURCE,
    ]);
    expect(timeframe).toBe("D");
    const rebuilt = buildPipelineSpec(nodes, edges, timeframe);
    expect("timeframe" in rebuilt).toBe(false);
  });

  it("D가 아닌 timeframe은 왕복 보존된다", () => {
    const spec: PipelineSpec = {
      nodes: [{ id: "a", type: "custom_tickers_source", params: {} }],
      edges: [],
      timeframe: "15m",
    };
    const { nodes, edges, timeframe } = pipelineSpecToCanvas(spec, [
      META_SOURCE,
    ]);
    expect(timeframe).toBe("15m");
    expect(buildPipelineSpec(nodes, edges, timeframe).timeframe).toBe("15m");
  });
});

describe("역할 포트(target_port) 왕복 — 4역할 배선 보존", () => {
  // 기존 갭: 캔버스가 target_port를 직렬화하지 않아 AI가 만든 4역할 스펙을
  // 캔버스에서 열고 저장하면 역할 배선이 조용히 발굴로 납작해졌다.
  const roleSpec: PipelineSpec = {
    nodes: [
      { id: "src", type: "custom_tickers_source", params: {} },
      { id: "liq", type: "box_breakout_filter", params: {} },
      { id: "tr", type: "trade", params: {} },
    ],
    edges: [
      { source: "src", target: "tr" },
      { source: "liq", target: "tr", target_port: "청산" },
    ],
  };

  it("역직렬화 시 target_port가 엣지 targetHandle로 실린다", () => {
    const { edges } = pipelineSpecToCanvas(roleSpec, [
      META_SOURCE,
      META_FILTER,
      META_TRADE,
    ]);
    const roleEdge = edges.find((e) => e.source === "liq")!;
    expect(roleEdge.targetHandle).toBe("청산");
    // 메타 대상의 키 없는 엣지 = 발굴 — 메타는 무명 핸들이 없으므로 명시 매핑.
    const plainEdge = edges.find((e) => e.source === "src")!;
    expect(plainEdge.targetHandle).toBe("발굴");
  });

  it("명시적 발굴 포트는 생략형으로 정준화된다 (백엔드 None=발굴과 동치)", () => {
    const explicit: PipelineSpec = {
      nodes: [
        { id: "src", type: "custom_tickers_source", params: {} },
        { id: "tr", type: "trade", params: {} },
      ],
      edges: [{ source: "src", target: "tr", target_port: "발굴" }],
    };
    const { nodes, edges } = pipelineSpecToCanvas(explicit, [
      META_SOURCE,
      META_TRADE,
    ]);
    expect(buildPipelineSpec(nodes, edges).edges).toEqual([
      { source: "src", target: "tr" },
    ]);
  });

  it("메타 아닌 대상의 키 없는 엣지는 핸들 없이 그대로다 (도입 전과 동일)", () => {
    const spec: PipelineSpec = {
      nodes: [
        { id: "a", type: "custom_tickers_source", params: {} },
        { id: "b", type: "box_breakout_filter", params: {} },
      ],
      edges: [{ source: "a", target: "b" }],
    };
    const { edges } = pipelineSpecToCanvas(spec, [META_SOURCE, META_FILTER]);
    expect(edges[0].targetHandle ?? undefined).toBeUndefined();
  });

  it("재직렬화가 역할 배선을 보존한다 (납작화 회귀 방지)", () => {
    const { nodes, edges } = pipelineSpecToCanvas(roleSpec, [
      META_SOURCE,
      META_FILTER,
      META_TRADE,
    ]);
    const rebuilt = buildPipelineSpec(nodes, edges);
    expect(rebuilt.edges).toEqual([
      { source: "src", target: "tr" },
      { source: "liq", target: "tr", target_port: "청산" },
    ]);
  });

  it("역할 아닌 targetHandle은 스펙에 싣지 않는다", () => {
    const nodes = [
      {
        id: "a",
        type: "swingNode",
        position: { x: 0, y: 0 },
        data: { label: "a", type: "custom_tickers_source", category: "source", params: {} },
      },
      {
        id: "b",
        type: "swingNode",
        position: { x: 0, y: 0 },
        data: { label: "b", type: "trade", category: "meta", params: {} },
      },
    ];
    const edges = [
      { id: "e1", source: "a", target: "b", targetHandle: "whatever" },
    ];
    const rebuilt = buildPipelineSpec(nodes as never[], edges as never[]);
    expect(rebuilt.edges).toEqual([{ source: "a", target: "b" }]);
  });
});

describe("disabled(우회) 왕복 보존", () => {
  // "정확히 한 비트만 다른 두 스펙"이 저장·재로드에서도 유지돼야 A/B가 성립한다
  // (.scratch/product-benchmark/issues/07 A·D항).
  it("역직렬화 시 disabled를 노드 데이터로 옮긴다", () => {
    const spec: PipelineSpec = {
      nodes: [
        { id: "a", type: "custom_tickers_source", params: {} },
        { id: "b", type: "box_breakout_filter", params: {}, disabled: true },
      ],
      edges: [{ source: "a", target: "b" }],
    };
    const { nodes } = pipelineSpecToCanvas(spec, [META_SOURCE, META_FILTER]);
    expect(nodes.find((n) => n.id === "a")!.data).toMatchObject({
      disabled: false,
    });
    expect(nodes.find((n) => n.id === "b")!.data).toMatchObject({
      disabled: true,
    });
  });

  it("직렬화 시 우회 노드에만 disabled를 싣는다", () => {
    const spec: PipelineSpec = {
      nodes: [
        { id: "a", type: "custom_tickers_source", params: {} },
        { id: "b", type: "box_breakout_filter", params: {}, disabled: true },
      ],
      edges: [{ source: "a", target: "b" }],
    };
    const { nodes, edges } = pipelineSpecToCanvas(spec, [
      META_SOURCE,
      META_FILTER,
    ]);
    const rebuilt = buildPipelineSpec(nodes, edges);

    expect(rebuilt.nodes[0].disabled).toBeUndefined(); // 기존 스펙과 동일 형태
    expect(rebuilt.nodes[1].disabled).toBe(true);
  });

  it("disabled 없는 옛 스펙은 그대로 로드된다 (하위호환)", () => {
    const legacy: PipelineSpec = {
      nodes: [{ id: "a", type: "custom_tickers_source", params: {} }],
      edges: [],
    };
    const { nodes, edges } = pipelineSpecToCanvas(legacy, [META_SOURCE]);
    expect(buildPipelineSpec(nodes, edges).nodes).toEqual([
      { id: "a", type: "custom_tickers_source", params: {} },
    ]);
  });
});
