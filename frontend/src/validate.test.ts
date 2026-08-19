import type { Edge, Node } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import type { NodeCategory, NodeMeta } from "./types";
import {
  BACKTEST_EXIT_RULE_KEYS,
  backtestExitRuleReason,
  bypassBlockedReason,
  dateRangeIssue,
  isBypassAllowed,
  isConnectionAllowed,
  isEmptyParamValue,
  paperExitRuleReason,
  validatePipelineForRun,
} from "./validate";

function makeNode(
  id: string,
  category: NodeCategory,
  params: Record<string, unknown> = {},
): Node {
  const data: CanvasNodeData = {
    label: id,
    type: `type_${category}`,
    category,
    params,
  };
  return { id, type: "swingNode", position: { x: 0, y: 0 }, data } as Node;
}

function makeEdge(source: string, target: string): Edge {
  return { id: `e-${source}-${target}`, source, target } as Edge;
}

function makeMeta(category: NodeCategory, required: string[] = []): NodeMeta {
  return {
    type: `type_${category}`,
    category,
    display_name: category,
    description: "",
    params_schema: { type: "object", properties: {}, required },
  };
}

const LIB: NodeMeta[] = [
  makeMeta("source"),
  makeMeta("filter"),
  makeMeta("score"),
  makeMeta("combine"),
  makeMeta("output"),
];

describe("validatePipelineForRun — 사이클 검출", () => {
  // 백엔드 _topological_sort의 미러 (.scratch/streamsets-ux/issues/02).
  it("flags every node participating in a cycle", () => {
    const nodes = [makeNode("a", "filter"), makeNode("b", "filter")];
    const edges = [makeEdge("a", "b"), makeEdge("b", "a")];

    const issues = validatePipelineForRun(nodes, edges, LIB);

    const cycleIssues = issues.filter((i) => i.reason.includes("순환"));
    expect(cycleIssues.map((i) => i.nodeId).sort()).toEqual(["a", "b"]);
  });

  it("reports no cycle issues for a DAG", () => {
    const nodes = [makeNode("s", "source"), makeNode("f", "filter")];
    const edges = [makeEdge("s", "f")];

    const issues = validatePipelineForRun(nodes, edges, LIB);

    expect(issues.filter((i) => i.reason.includes("순환"))).toHaveLength(0);
  });
});

describe("isConnectionAllowed — 연결 시점 max_inputs 차단", () => {
  const source = makeNode("s", "source");
  const source2 = makeNode("s2", "source");
  const filter = makeNode("f", "filter");
  const combine = makeNode("c", "combine");

  it("allows first input into a filter", () => {
    expect(
      isConnectionAllowed({ source: "s", target: "f" }, [source, filter], []),
    ).toBe(true);
  });

  it("rejects a second input into max_inputs=1 categories", () => {
    const edges = [makeEdge("s", "f")];
    expect(
      isConnectionAllowed(
        { source: "s2", target: "f" },
        [source, source2, filter],
        edges,
      ),
    ).toBe(false);
  });

  it("allows additional inputs into combine (가변 입력)", () => {
    const edges = [makeEdge("s", "c"), makeEdge("s2", "c")];
    expect(
      isConnectionAllowed(
        { source: "f", target: "c" },
        [source, source2, filter, combine],
        edges,
      ),
    ).toBe(true);
  });

  it("rejects duplicate edges (same source→target)", () => {
    const edges = [makeEdge("s", "c")];
    expect(
      isConnectionAllowed({ source: "s", target: "c" }, [source, combine], edges),
    ).toBe(false);
  });

  it("rejects self-loops and unknown targets", () => {
    expect(isConnectionAllowed({ source: "f", target: "f" }, [filter], [])).toBe(
      false,
    );
    expect(
      isConnectionAllowed({ source: "s", target: "ghost" }, [source], []),
    ).toBe(false);
  });
});

describe("isEmptyParamValue", () => {
  it("treats undefined/null/빈문자열 as empty", () => {
    expect(isEmptyParamValue(undefined)).toBe(true);
    expect(isEmptyParamValue(null)).toBe(true);
    expect(isEmptyParamValue("")).toBe(true);
  });

  it("treats 0/false/배열 as non-empty (유효한 값)", () => {
    expect(isEmptyParamValue(0)).toBe(false);
    expect(isEmptyParamValue(false)).toBe(false);
    expect(isEmptyParamValue([])).toBe(false);
  });
});

describe("validatePipelineForRun — 우회(bypass) 규칙", () => {
  // 백엔드 BYPASS_FORBIDDEN_CATEGORIES의 미러 — 실행 버튼 단계에서 막고
  // 이유를 보여준다 (.scratch/product-benchmark/issues/07 D항).
  function bypassed(id: string, category: NodeCategory): Node {
    const n = makeNode(id, category);
    (n.data as CanvasNodeData).disabled = true;
    return n;
  }

  it("허용 카테고리(filter/score/output)의 우회는 통과시킨다", () => {
    const nodes = [makeNode("s", "source"), bypassed("f", "filter")];
    const edges = [makeEdge("s", "f")];
    expect(validatePipelineForRun(nodes, edges, LIB)).toEqual([]);
  });

  it("source 우회는 이유와 함께 막는다", () => {
    const issues = validatePipelineForRun([bypassed("s", "source")], [], LIB);
    expect(issues).toHaveLength(1);
    expect(issues[0].nodeId).toBe("s");
    expect(issues[0].reason).toMatch(/우회/);
  });

  it("combine·meta 우회도 막는다", () => {
    const nodes = [
      makeNode("s", "source"),
      makeNode("s2", "source"),
      bypassed("c", "combine"),
    ];
    const edges = [makeEdge("s", "c"), makeEdge("s2", "c")];
    expect(validatePipelineForRun(nodes, edges, LIB)).toHaveLength(1);

    const metaNodes = [makeNode("s", "source"), bypassed("m", "meta")];
    expect(
      validatePipelineForRun(metaNodes, [makeEdge("s", "m")], [
        ...LIB,
        makeMeta("meta"),
      ]),
    ).toHaveLength(1);
  });

  it("우회하지 않은 source/combine/meta는 그대로 유효", () => {
    const nodes = [makeNode("s", "source"), makeNode("f", "filter")];
    expect(validatePipelineForRun(nodes, [makeEdge("s", "f")], LIB)).toEqual([]);
  });
});

describe("isBypassAllowed", () => {
  it("source/combine/meta만 금지", () => {
    expect(isBypassAllowed("filter")).toBe(true);
    expect(isBypassAllowed("score")).toBe(true);
    expect(isBypassAllowed("output")).toBe(true);
    expect(isBypassAllowed("liquidation")).toBe(true);
    expect(isBypassAllowed("source")).toBe(false);
    expect(isBypassAllowed("combine")).toBe(false);
    expect(isBypassAllowed("meta")).toBe(false);
  });

  it("금지 카테고리는 사람이 읽을 이유를 준다", () => {
    expect(bypassBlockedReason("source")).toBeTruthy();
    expect(bypassBlockedReason("filter")).toBeNull();
  });
});

describe("dateRangeIssue — 기간 역전", () => {
  it("end < start 면 사유를 낸다", () => {
    expect(dateRangeIssue({ start_date: "2024-06-01", end_date: "2024-01-31" })).toBe(
      "기간이 거꾸로입니다 — 시작 2024-06-01 → 종료 2024-01-31",
    );
  });

  it("같은 날은 허용한다 (백엔드 검증도 end >= start)", () => {
    expect(dateRangeIssue({ start_date: "2024-01-01", end_date: "2024-01-01" })).toBeNull();
  });

  it("정상 기간은 null", () => {
    expect(dateRangeIssue({ start_date: "2024-01-01", end_date: "2024-03-31" })).toBeNull();
  });

  it("한쪽이 비었으면 건너뛴다 — 필수 누락 검사의 몫", () => {
    expect(dateRangeIssue({ start_date: "2024-01-01" })).toBeNull();
    expect(dateRangeIssue({ start_date: "2024-01-01", end_date: "" })).toBeNull();
    expect(dateRangeIssue({ start_date: null, end_date: "2024-01-01" })).toBeNull();
  });

  it("날짜 파라미터가 없는 노드는 무관", () => {
    expect(dateRangeIssue({ period: 20 })).toBeNull();
  });

  it("연도를 넘겨도 문자열 비교가 시간순과 일치한다", () => {
    expect(dateRangeIssue({ start_date: "2025-01-01", end_date: "2024-12-31" })).not.toBeNull();
    expect(dateRangeIssue({ start_date: "2024-12-31", end_date: "2025-01-01" })).toBeNull();
  });
});

describe("validatePipelineForRun — 기간 역전 배선", () => {
  const META_LIB: NodeMeta[] = [makeMeta("source"), makeMeta("meta")];

  it("역전된 meta 노드를 실행 전에 잡는다", () => {
    const nodes = [
      makeNode("src", "source"),
      makeNode("bt", "meta", { start_date: "2024-06-01", end_date: "2024-01-31" }),
    ];
    const issues = validatePipelineForRun(nodes, [makeEdge("src", "bt")], META_LIB);
    expect(issues).toEqual([
      { nodeId: "bt", reason: "기간이 거꾸로입니다 — 시작 2024-06-01 → 종료 2024-01-31" },
    ]);
  });

  it("정상 기간이면 통과한다", () => {
    const nodes = [
      makeNode("src", "source"),
      makeNode("bt", "meta", { start_date: "2024-01-01", end_date: "2024-03-31" }),
    ];
    expect(validatePipelineForRun(nodes, [makeEdge("src", "bt")], META_LIB)).toEqual([]);
  });

  it("필수 누락이 먼저면 기간 사유를 중복으로 쌓지 않는다", () => {
    const lib = [makeMeta("source"), makeMeta("meta", ["max_positions"])];
    const nodes = [
      makeNode("src", "source"),
      makeNode("bt", "meta", { start_date: "2024-06-01", end_date: "2024-01-31" }),
    ];
    const issues = validatePipelineForRun(nodes, [makeEdge("src", "bt")], lib);
    expect(issues).toHaveLength(1);
    expect(issues[0].reason).toContain("필수 파라미터 누락");
  });
});

// ── 백테스트 청산 규칙 (감사 F-11) ──────────────────────────────────────────
//
// 백엔드 `TradeParams._validate`(mode=백테스트 분기)의 미러. 이 게이트가 없던
// 동안 프론트는 통과시키고 사용자는 실행 후 pydantic 원문을 봤다.
// **실테스트와 규칙 집합이 다르다** — hold_days는 인정, account_stop_pct는 불인정.

function makeTradeNode(id: string, params: Record<string, unknown>): Node {
  const data: CanvasNodeData = {
    label: id,
    type: "trade",
    category: "meta",
    params,
  };
  return { id, type: "swingNode", position: { x: 0, y: 0 }, data } as Node;
}

const TRADE_LIB: NodeMeta[] = [
  makeMeta("source"),
  {
    type: "trade",
    category: "meta",
    display_name: "Trade",
    description: "",
    params_schema: { type: "object", properties: {} },
  },
];

describe("backtestExitRuleReason — 백엔드 TradeParams(mode=백테스트) 미러", () => {
  it("백테스트 청산 규칙 키는 정확히 셋이다", () => {
    expect([...BACKTEST_EXIT_RULE_KEYS]).toEqual([
      "hold_days",
      "stop_loss_pct",
      "take_profit_pct",
    ]);
  });

  it("청산 규칙이 하나도 없는 백테스트는 사유가 붙는다", () => {
    expect(backtestExitRuleReason("trade", { mode: "백테스트" })).toContain(
      "청산 규칙",
    );
    // mode 미지정 = 백엔드 기본값 백테스트 — 같은 판정이어야 한다
    expect(backtestExitRuleReason("trade", {})).toContain("청산 규칙");
  });

  it.each(BACKTEST_EXIT_RULE_KEYS)("%s 하나만 있어도 통과한다", (key) => {
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", [key]: 3 }),
    ).toBeNull();
  });

  it("account_stop_pct는 백테스트 청산 규칙이 아니다 (실테스트와 갈리는 지점)", () => {
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", account_stop_pct: 0.1 }),
    ).not.toBeNull();
  });

  it("hold_days는 백테스트 청산 규칙이다 (실테스트와 갈리는 지점)", () => {
    expect(
      paperExitRuleReason("trade", { mode: "실테스트", hold_days: 3 }),
    ).not.toBeNull();
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", hold_days: 3 }),
    ).toBeNull();
  });

  it("빈 문자열·null은 값이 아니다", () => {
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", stop_loss_pct: "" }),
    ).not.toBeNull();
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", hold_days: null }),
    ).not.toBeNull();
  });

  // 0은 "비어 있음"이 아니다(isEmptyParamValue 규약 공유) — 즉 "배선은 됐다"고
  // 본다. 그 값이 **유효한 범위**인지(hold_days는 ge=1)는 백엔드 pydantic의
  // 몫이고, 이 게이트가 흉내 낼 대상이 아니다. 여기서 겹쳐 잡으면 두 곳에서
  // 범위를 정의하게 된다.
  it("0은 '비어 있음'이 아니다 — 범위 유효성은 백엔드 몫", () => {
    expect(
      backtestExitRuleReason("trade", { mode: "백테스트", hold_days: 0 }),
    ).toBeNull();
  });

  it("실테스트·실운영은 여기서 막지 않는다 (각자의 규칙이 따로 있다)", () => {
    expect(backtestExitRuleReason("trade", { mode: "실테스트" })).toBeNull();
    expect(backtestExitRuleReason("trade", { mode: "실운영" })).toBeNull();
  });

  it("trade가 아닌 노드는 무관하다", () => {
    expect(backtestExitRuleReason("some_filter", {})).toBeNull();
  });
});

describe("validatePipelineForRun — 백테스트 청산 경로 배선", () => {
  it("청산 규칙 없는 백테스트 Trade를 실행 전에 잡는다", () => {
    const nodes = [
      makeNode("src", "source"),
      makeTradeNode("trade-1", { mode: "백테스트", max_positions: 3 }),
    ];
    const issues = validatePipelineForRun(
      nodes,
      [makeEdge("src", "trade-1")],
      TRADE_LIB,
    );
    expect(issues).toHaveLength(1);
    expect(issues[0].nodeId).toBe("trade-1");
    expect(issues[0].reason).toContain("청산 규칙");
  });

  it("hold_days만 배선해도 실행 게이트를 통과한다", () => {
    const nodes = [
      makeNode("src", "source"),
      makeTradeNode("trade-1", { mode: "백테스트", hold_days: 5 }),
    ];
    expect(
      validatePipelineForRun(nodes, [makeEdge("src", "trade-1")], TRADE_LIB),
    ).toEqual([]);
  });
});
