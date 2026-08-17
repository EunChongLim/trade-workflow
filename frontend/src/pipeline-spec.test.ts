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
