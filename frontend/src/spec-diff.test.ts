/** 두 런의 스펙 스냅샷 diff (.scratch/product-benchmark/issues/08 B-5).
 *
 *  이 함수의 계약은 "이 두 런이 정확히 무엇이 달랐나"를 **기억이 아니라
 *  데이터가** 말하게 하는 것 — 그래서 케이스를 두텁게 고정한다.
 */
import { describe, expect, it } from "vitest";

import {
  diffPipelineSpecs,
  type SpecNodeSnapshot,
  type SpecSnapshot,
} from "./spec-diff";

/** 3층 파이프라인 — 이 테스트들의 A 기준선. */
function baseline(): SpecSnapshot {
  return {
    nodes: [
      { id: "src", type: "all_market_source", params: { include_kosdaq: false } },
      { id: "ma", type: "moving_average_aligned_filter", params: { short: 20 } },
      { id: "trade", type: "trade", params: { stop_loss_pct: 0.03 } },
    ],
    edges: [
      { source: "src", target: "ma" },
      { source: "ma", target: "trade" },
    ],
  };
}

describe("diffPipelineSpecs", () => {
  it("완전히 같은 스펙은 차이 0건 + identical", () => {
    const diff = diffPipelineSpecs(baseline(), baseline());
    expect(diff.entries).toEqual([]);
    expect(diff.identical).toBe(true);
  });

  it("B에만 있는 노드는 추가로 보고한다", () => {
    const b = baseline();
    b.nodes.push({ id: "sector", type: "sector_trend_filter", params: {} });
    b.edges.push({ source: "ma", target: "sector" });

    const diff = diffPipelineSpecs(baseline(), b);
    expect(diff.identical).toBe(false);
    expect(diff.entries).toContainEqual({
      kind: "node-added",
      nodeId: "sector",
      nodeType: "sector_trend_filter",
    });
  });

  it("A에만 있는 노드는 삭제로 보고한다", () => {
    const a = baseline();
    a.nodes.push({ id: "rsi", type: "rsi_range_filter", params: { low: 30 } });

    const diff = diffPipelineSpecs(a, baseline());
    expect(diff.entries).toContainEqual({
      kind: "node-removed",
      nodeId: "rsi",
      nodeType: "rsi_range_filter",
    });
  });

  it("같은 노드의 파라미터 변경은 before → after로 보고한다", () => {
    const b = baseline();
    b.nodes[2] = { id: "trade", type: "trade", params: { stop_loss_pct: 0.05 } };

    const diff = diffPipelineSpecs(baseline(), b);
    expect(diff.entries).toContainEqual({
      kind: "param-changed",
      nodeId: "trade",
      nodeType: "trade",
      param: "stop_loss_pct",
      before: 0.03,
      after: 0.05,
    });
  });

  it("파라미터 신설·삭제도 변경으로 잡는다 (undefined 한쪽)", () => {
    const b = baseline();
    b.nodes[1] = {
      id: "ma",
      type: "moving_average_aligned_filter",
      params: { short: 20, long: 120 },
    };

    const diff = diffPipelineSpecs(baseline(), b);
    expect(diff.entries).toContainEqual({
      kind: "param-changed",
      nodeId: "ma",
      nodeType: "moving_average_aligned_filter",
      param: "long",
      before: undefined,
      after: 120,
    });
  });

  it("배열·객체 파라미터는 깊은 비교 — 값이 같으면 잡음 없음", () => {
    const a: SpecSnapshot = {
      nodes: [{ id: "size", type: "market_cap_size_filter", params: { sizes: ["large", "mid"] } }],
      edges: [],
    };
    const same: SpecSnapshot = {
      nodes: [{ id: "size", type: "market_cap_size_filter", params: { sizes: ["large", "mid"] } }],
      edges: [],
    };
    expect(diffPipelineSpecs(a, same).entries).toEqual([]);

    const changed: SpecSnapshot = {
      nodes: [{ id: "size", type: "market_cap_size_filter", params: { sizes: ["large"] } }],
      edges: [],
    };
    expect(diffPipelineSpecs(a, changed).entries).toContainEqual({
      kind: "param-changed",
      nodeId: "size",
      nodeType: "market_cap_size_filter",
      param: "sizes",
      before: ["large", "mid"],
      after: ["large"],
    });
  });

  it("우회 상태 변경(이슈 07)은 별도 종류로 보고한다 — 활성 → 우회", () => {
    const b = baseline();
    b.nodes[1] = { ...b.nodes[1], disabled: true };

    const diff = diffPipelineSpecs(baseline(), b);
    expect(diff.entries).toContainEqual({
      kind: "bypass-changed",
      nodeId: "ma",
      nodeType: "moving_average_aligned_filter",
      before: false,
      after: true,
    });
    // 우회는 파라미터가 아니다 — param-changed로 새어나오면 안 된다.
    expect(diff.entries.filter((e) => e.kind === "param-changed")).toEqual([]);
  });

  it("우회 → 활성도 같은 종류로 방향만 바뀐다", () => {
    const a = baseline();
    a.nodes[1] = { ...a.nodes[1], disabled: true };

    const diff = diffPipelineSpecs(a, baseline());
    expect(diff.entries).toContainEqual({
      kind: "bypass-changed",
      nodeId: "ma",
      nodeType: "moving_average_aligned_filter",
      before: true,
      after: false,
    });
  });

  it("disabled: false는 키 없음과 같다 — 잡음을 만들지 않는다", () => {
    const b = baseline();
    b.nodes = b.nodes.map((n) => ({ ...n, disabled: false }));
    expect(diffPipelineSpecs(baseline(), b).entries).toEqual([]);
  });

  it("엣지 추가·삭제를 목록으로 보고한다 (연결 순서 변경)", () => {
    const b = baseline();
    // ma를 건너뛰도록 재배선: src → trade
    b.edges = [{ source: "src", target: "trade" }];

    const diff = diffPipelineSpecs(baseline(), b);
    expect(diff.entries).toContainEqual({
      kind: "edge-removed",
      source: "src",
      target: "ma",
    });
    expect(diff.entries).toContainEqual({
      kind: "edge-removed",
      source: "ma",
      target: "trade",
    });
    expect(diff.entries).toContainEqual({
      kind: "edge-added",
      source: "src",
      target: "trade",
    });
  });

  it("역할 포트만 바뀐 재배선은 같은 연결로 묻히지 않는다 (target_port)", () => {
    // 발굴↔청산 재배선처럼 source·target은 그대로인데 역할 포트만 바뀌는
    // 경우 — 전략이 달라지는 변화인데 source/target만 보면 무차이로 읽힌다.
    const nodes: SpecNodeSnapshot[] = [
      { id: "liq", type: "liquidation_rule" },
      { id: "trade", type: "trade" },
    ];
    const a: SpecSnapshot = {
      nodes,
      edges: [{ source: "liq", target: "trade", target_port: "발굴" }],
    };
    const b: SpecSnapshot = {
      nodes,
      edges: [{ source: "liq", target: "trade", target_port: "청산" }],
    };

    const diff = diffPipelineSpecs(a, b);
    expect(diff.identical).toBe(false);
    expect(diff.entries).toContainEqual({
      kind: "edge-removed",
      source: "liq",
      target: "trade",
      target_port: "발굴",
    });
    expect(diff.entries).toContainEqual({
      kind: "edge-added",
      source: "liq",
      target: "trade",
      target_port: "청산",
    });
  });

  it("포트 없음과 빈 문자열은 같은 연결로 본다 (백엔드 _edge_key와 같은 정규화)", () => {
    const nodes: SpecNodeSnapshot[] = [
      { id: "liq", type: "liquidation_rule" },
      { id: "trade", type: "trade" },
    ];
    const a: SpecSnapshot = {
      nodes,
      edges: [{ source: "liq", target: "trade" }],
    };
    const b: SpecSnapshot = {
      nodes,
      edges: [{ source: "liq", target: "trade", target_port: "" }],
    };
    expect(diffPipelineSpecs(a, b).identical).toBe(true);
  });

  it("구분자를 품은 id도 엣지가 묻히지 않는다 (키 충돌 회귀)", () => {
    // `a->b`+`c` 와 `a`+`b->c` — 문자열 연결 키였다면 둘 다 "a->b->c"라
    // 서로 다른 두 엣지가 하나로 묻힌다.
    const nodes: SpecNodeSnapshot[] = [
      { id: "a->b", type: "all_market_source" },
      { id: "c", type: "trade" },
      { id: "a", type: "moving_average_aligned_filter" },
      { id: "b->c", type: "result_list" },
    ];
    const a: SpecSnapshot = {
      nodes,
      edges: [{ source: "a->b", target: "c" }],
    };
    const b: SpecSnapshot = {
      nodes,
      edges: [{ source: "a", target: "b->c" }],
    };

    const diff = diffPipelineSpecs(a, b);
    expect(diff.identical).toBe(false);
    expect(diff.entries).toContainEqual({
      kind: "edge-removed",
      source: "a->b",
      target: "c",
    });
    expect(diff.entries).toContainEqual({
      kind: "edge-added",
      source: "a",
      target: "b->c",
    });
  });

  it("엣지 순서만 다른 스펙은 차이가 아니다 (집합 비교)", () => {
    const b = baseline();
    b.edges = [...b.edges].reverse();
    expect(diffPipelineSpecs(baseline(), b).identical).toBe(true);
  });

  it("id가 바뀌어도 그 타입이 양쪽에 하나뿐이면 같은 노드로 짝짓는다", () => {
    const b: SpecSnapshot = {
      nodes: [
        { id: "src", type: "all_market_source", params: { include_kosdaq: false } },
        { id: "ma_2", type: "moving_average_aligned_filter", params: { short: 10 } },
        { id: "trade", type: "trade", params: { stop_loss_pct: 0.03 } },
      ],
      edges: [
        { source: "src", target: "ma_2" },
        { source: "ma_2", target: "trade" },
      ],
    };
    const diff = diffPipelineSpecs(baseline(), b);
    // 추가/삭제가 아니라 파라미터 변경 한 건으로 읽혀야 한다.
    expect(diff.entries).toEqual([
      {
        kind: "param-changed",
        nodeId: "ma",
        nodeType: "moving_average_aligned_filter",
        param: "short",
        before: 20,
        after: 10,
      },
    ]);
  });

  it("같은 타입이 여러 개면 짝짓지 않고 추가/삭제로 정직하게 보고한다", () => {
    const a: SpecSnapshot = {
      nodes: [
        { id: "f1", type: "rsi_range_filter", params: { low: 30 } },
        { id: "f2", type: "rsi_range_filter", params: { low: 40 } },
      ],
      edges: [],
    };
    const b: SpecSnapshot = {
      nodes: [
        { id: "f1", type: "rsi_range_filter", params: { low: 30 } },
        { id: "x9", type: "rsi_range_filter", params: { low: 40 } },
        { id: "x8", type: "rsi_range_filter", params: { low: 50 } },
      ],
      edges: [],
    };
    const diff = diffPipelineSpecs(a, b);
    expect(diff.entries).toContainEqual({
      kind: "node-removed",
      nodeId: "f2",
      nodeType: "rsi_range_filter",
    });
    expect(
      diff.entries.filter((e) => e.kind === "node-added").length,
    ).toBe(2);
  });

  it("빈 스펙끼리는 동일 — 스냅샷 없는 옛 런도 터지지 않는다", () => {
    const empty: SpecSnapshot = { nodes: [], edges: [] };
    expect(diffPipelineSpecs(empty, empty).identical).toBe(true);
  });

  it("차이 나열 순서는 추가 → 삭제 → 파라미터 → 우회 → 엣지", () => {
    const a: SpecSnapshot = {
      nodes: [
        { id: "src", type: "all_market_source", params: {} },
        { id: "ma", type: "moving_average_aligned_filter", params: { short: 20 } },
        { id: "old", type: "rsi_range_filter", params: {} },
      ],
      edges: [{ source: "src", target: "ma" }],
    };
    const b: SpecSnapshot = {
      nodes: [
        { id: "src", type: "all_market_source", params: {} },
        {
          id: "ma",
          type: "moving_average_aligned_filter",
          params: { short: 60 },
          disabled: true,
        },
        { id: "new", type: "sector_trend_filter", params: {} },
      ],
      edges: [{ source: "src", target: "new" }],
    };
    expect(diffPipelineSpecs(a, b).entries.map((e) => e.kind)).toEqual([
      "node-added",
      "node-removed",
      "param-changed",
      "bypass-changed",
      "edge-added",
      "edge-removed",
    ]);
  });
});
