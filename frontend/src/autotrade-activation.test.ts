/**
 * 자동매매 활성화 전 안내 — 백엔드 `PUT /autotrade/active-spec` 가드의 미러.
 *
 * 프론트는 조기 안내다(최종 방어선은 백엔드 422 + TradeNode 자신). 여기서
 * 지키는 것은 둘:
 *   - 활성화 버튼이 "내가 검증한 것과 다른 것이 돈다"를 숨기지 않는다.
 *   - `백테스트`는 한 톨도 막히지 않는다 — 분석 평면은 4역할을 전부 실행한다.
 */

import type { Edge, Node } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import type { NodeMeta, PipelineSpec } from "./types";
import {
  PAPER_EXIT_RULE_KEYS,
  ROLE_ONLY_NODE_TYPES,
  UNRUN_PAPER_ROLES,
  autotradeActivationIssues,
  paperExitRuleReason,
  tradeMode,
  validatePipelineForRun,
} from "./validate";

const PAPER_OK = { mode: "실테스트", max_positions: 1, stop_loss_pct: 0.05 };

function spec(
  nodes: PipelineSpec["nodes"],
  edges: (PipelineSpec["edges"][number] & { target_port?: string })[],
): PipelineSpec {
  return { nodes, edges };
}

describe("paperExitRuleReason — 백엔드 TradeParams.paper_exit_rules 미러", () => {
  it("실테스트 청산 규칙 키는 정확히 셋이다", () => {
    expect([...PAPER_EXIT_RULE_KEYS]).toEqual([
      "stop_loss_pct",
      "take_profit_pct",
      "account_stop_pct",
    ]);
  });

  it("청산 규칙이 하나도 없는 실테스트는 사유가 붙는다", () => {
    const reason = paperExitRuleReason("trade", { mode: "실테스트" });
    expect(reason).toContain("청산 규칙");
  });

  it.each(PAPER_EXIT_RULE_KEYS)("%s 하나만 있어도 통과한다", (key) => {
    expect(paperExitRuleReason("trade", { mode: "실테스트", [key]: 0.05 })).toBeNull();
  });

  it("hold_days는 청산 규칙이 아니다 — 실테스트는 hold_days를 쓰지 않는다", () => {
    expect(paperExitRuleReason("trade", { mode: "실테스트", hold_days: 3 })).not.toBeNull();
  });

  it("빈 문자열은 값이 아니다", () => {
    expect(
      paperExitRuleReason("trade", { mode: "실테스트", stop_loss_pct: "" }),
    ).not.toBeNull();
  });

  it("백테스트는 청산 규칙이 없어도 여기서 막지 않는다", () => {
    expect(paperExitRuleReason("trade", { mode: "백테스트" })).toBeNull();
    expect(paperExitRuleReason("trade", {})).toBeNull();
    expect(tradeMode({})).toBe("백테스트");
  });

  it("trade가 아닌 노드는 무관하다", () => {
    expect(paperExitRuleReason("some_filter", { mode: "실테스트" })).toBeNull();
  });
});

describe("validatePipelineForRun — 실테스트 청산 경로", () => {
  const LIBRARY: NodeMeta[] = [
    {
      type: "trade",
      category: "meta",
      display_name: "Trade",
      description: "",
      params_schema: { type: "object", properties: {} },
    },
    {
      type: "custom_tickers_source",
      category: "source",
      display_name: "사용자 정의 종목",
      description: "",
      params_schema: { type: "object", properties: {} },
    },
  ];

  function canvas(params: Record<string, unknown>): {
    nodes: Node[];
    edges: Edge[];
  } {
    const src: CanvasNodeData = {
      label: "src",
      type: "custom_tickers_source",
      category: "source",
      params: {},
    };
    const tr: CanvasNodeData = {
      label: "Trade",
      type: "trade",
      category: "meta",
      params,
    };
    return {
      nodes: [
        { id: "src", position: { x: 0, y: 0 }, data: src } as Node,
        { id: "tr", position: { x: 0, y: 0 }, data: tr } as Node,
      ],
      edges: [{ id: "e", source: "src", target: "tr" }],
    };
  }

  it("청산 없는 실테스트 노드를 실행 전에 빨간 노드로 만든다", () => {
    const { nodes, edges } = canvas({ mode: "실테스트" });
    const issues = validatePipelineForRun(nodes, edges, LIBRARY);
    expect(issues.map((i) => i.nodeId)).toEqual(["tr"]);
    expect(issues[0].reason).toContain("청산 규칙");
  });

  it("청산이 있으면 통과한다", () => {
    const { nodes, edges } = canvas(PAPER_OK);
    expect(validatePipelineForRun(nodes, edges, LIBRARY)).toEqual([]);
  });

  // 개정(감사 F-11): 예전엔 "백테스트는 청산 없이도 통과"였다. 백엔드
  // `TradeParams`는 백테스트에도 청산 규칙을 요구하는데 프론트만 통과시켜,
  // 사용자가 실행 후 422 원문을 보던 자리다. 지금 지키는 것은 원래 의도대로
  // **실테스트 규칙이 백테스트로 번지지 않는 것** — 두 집합은 다르다.
  it("실테스트 규칙이 백테스트로 번지지 않는다 — hold_days만으로 통과", () => {
    const { nodes, edges } = canvas({ mode: "백테스트", hold_days: 5 });
    expect(validatePipelineForRun(nodes, edges, LIBRARY)).toEqual([]);
  });

  it("백테스트의 사유는 백테스트 규칙으로 말한다 (account_stop_pct는 안 센다)", () => {
    const { nodes, edges } = canvas({ mode: "백테스트", account_stop_pct: 0.1 });
    const issues = validatePipelineForRun(nodes, edges, LIBRARY);
    expect(issues.map((i) => i.nodeId)).toEqual(["tr"]);
    expect(issues[0].reason).toContain("백테스트는 청산 규칙");
  });
});

describe("autotradeActivationIssues — 실행되지 않는 역할 배선", () => {
  it("무인이 실행하지 않는 역할은 정확히 셋이다", () => {
    expect([...UNRUN_PAPER_ROLES]).toEqual(["퇴출", "타점", "청산"]);
  });

  it("발굴만 배선한 실테스트 스펙은 통과한다", () => {
    const s = spec(
      [
        { id: "src", type: "custom_tickers_source", params: {} },
        { id: "tr", type: "trade", params: PAPER_OK },
      ],
      [{ source: "src", target: "tr" }],
    );
    expect(autotradeActivationIssues(s)).toEqual([]);
  });

  it.each(UNRUN_PAPER_ROLES)("%s 포트 배선은 활성화를 막는다", (role) => {
    const s = spec(
      [
        { id: "src", type: "custom_tickers_source", params: {} },
        { id: "wl", type: "watchlist_source", params: {} },
        { id: "tr", type: "trade", params: PAPER_OK },
      ],
      [
        { source: "src", target: "tr" },
        { source: "wl", target: "tr", target_port: role },
      ],
    );
    const issues = autotradeActivationIssues(s);
    expect(issues).toHaveLength(1);
    expect(issues[0]).toContain("발굴 역할만");
    expect(issues[0]).toContain(role);
  });

  it.each(ROLE_ONLY_NODE_TYPES)(
    "%s 노드가 발굴로 납작해져 있어도 잡는다",
    (type) => {
      // 캔버스가 만드는 스펙에는 target_port가 실리지 않는다 — 역할 전용
      // 노드 자체가 남는 것이 유일한 단서다.
      const s = spec(
        [
          { id: "role", type, params: {} },
          { id: "tr", type: "trade", params: PAPER_OK },
        ],
        [{ source: "role", target: "tr" }],
      );
      const issues = autotradeActivationIssues(s);
      expect(issues).toHaveLength(1);
      expect(issues[0]).toContain(type);
    },
  );

  it("청산 경로 없음도 같은 자리에서 잡는다", () => {
    const s = spec(
      [
        { id: "src", type: "custom_tickers_source", params: {} },
        { id: "tr", type: "trade", params: { mode: "실테스트" } },
      ],
      [{ source: "src", target: "tr" }],
    );
    expect(autotradeActivationIssues(s)[0]).toContain("청산 규칙");
  });

  it("실테스트 노드가 없으면 아무것도 보지 않는다", () => {
    const s = spec(
      [
        { id: "pos", type: "positions_source", params: {} },
        { id: "liq", type: "liquidation_signal", params: {} },
        { id: "bt", type: "trade", params: { mode: "백테스트" } },
      ],
      [
        { source: "pos", target: "liq" },
        { source: "liq", target: "bt", target_port: "청산" },
      ],
    );
    expect(autotradeActivationIssues(s)).toEqual([]);
  });

  it("실테스트 상류가 아닌 역할 노드는 막지 않는다", () => {
    const s = spec(
      [
        { id: "src", type: "custom_tickers_source", params: {} },
        { id: "pos", type: "positions_source", params: {} },
        { id: "liq", type: "liquidation_signal", params: {} },
        { id: "bt", type: "trade", params: { mode: "백테스트" } },
        { id: "tr", type: "trade", params: PAPER_OK },
      ],
      [
        { source: "src", target: "tr" },
        { source: "pos", target: "liq" },
        { source: "liq", target: "bt", target_port: "청산" },
      ],
    );
    expect(autotradeActivationIssues(s)).toEqual([]);
  });
});
