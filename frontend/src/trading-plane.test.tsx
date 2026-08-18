/**
 * 거래 평면 프론트 가드 (이슈 15 C·E항).
 *
 * 프론트는 **조기 안내**다 — 최종 방어선은 백엔드(`/pipeline/run` 403 ·
 * `/ws/pipeline/run` fatal · TradeNode 자신). 여기서 지키는 것은 두 가지:
 *   - 멤버에게 못 쓸 것을 내밀지 않는다(mode 선택지 비활성 + 사유).
 *   - `백테스트`는 **한 톨도** 막히지 않는다 — 과잉 차단이 분석 평면을 망친다.
 */

import { render, screen } from "@testing-library/react";
import type { Edge, Node } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import { ParameterPanel } from "./ParameterPanel";
import type { NodeMeta } from "./types";
import {
  ORDER_PLACING_TRADE_MODES,
  ownerOnlyModeReason,
  ownerOnlyNodeReason,
  validatePipelineForRun,
} from "./validate";

const TRADE_META: NodeMeta = {
  type: "trade",
  category: "meta",
  display_name: "Trade",
  description: "",
  params_schema: {
    type: "object",
    properties: {
      mode: {
        title: "mode",
        type: "string",
        enum: ["백테스트", "실테스트", "실운영"],
      },
    },
  },
};
const SOURCE_META: NodeMeta = {
  type: "custom_tickers_source",
  category: "source",
  display_name: "사용자 정의 종목",
  description: "",
  params_schema: { type: "object", properties: {} },
};
const LIBRARY = [TRADE_META, SOURCE_META];

function graph(mode: string): { nodes: Node[]; edges: Edge[] } {
  return {
    nodes: [
      {
        id: "src",
        position: { x: 0, y: 0 },
        data: {
          label: "사용자 정의 종목",
          type: "custom_tickers_source",
          category: "source",
          params: {},
        } satisfies CanvasNodeData,
      },
      {
        id: "tr",
        position: { x: 0, y: 0 },
        data: {
          label: "Trade",
          type: "trade",
          category: "meta",
          // 실테스트는 "청산 규칙 최소 1개"가 계약이다(paperExitRuleReason).
          // 여기서 재는 것은 거래 평면 판정이므로 청산은 채워 둔다.
          params: { mode, stop_loss_pct: 0.05 },
        } satisfies CanvasNodeData,
      },
    ],
    edges: [{ id: "e", source: "src", target: "tr" }],
  };
}

// ── 판정 함수 (백엔드 미러) ────────────────────────────────────────────────

describe("ownerOnlyModeReason — 백엔드 ORDER_PLACING_TRADE_MODES의 미러", () => {
  it("주문을 내는 모드는 정확히 둘이다", () => {
    expect([...ORDER_PLACING_TRADE_MODES]).toEqual(["실테스트", "실운영"]);
  });

  it("멤버에게 실테스트·실운영은 사유가 붙는다", () => {
    for (const mode of ORDER_PLACING_TRADE_MODES) {
      expect(ownerOnlyModeReason(mode, false)).toContain("소유자");
    }
  });

  it("백테스트는 멤버에게도 막히지 않는다", () => {
    expect(ownerOnlyModeReason("백테스트", false)).toBeNull();
  });

  it("소유자는 어떤 모드도 막히지 않는다", () => {
    for (const mode of ["백테스트", ...ORDER_PLACING_TRADE_MODES]) {
      expect(ownerOnlyModeReason(mode, true)).toBeNull();
    }
  });

  it("mode 미지정은 백엔드와 같이 백테스트로 읽는다", () => {
    expect(ownerOnlyNodeReason("trade", {}, false)).toBeNull();
    expect(ownerOnlyNodeReason("trade", { mode: null }, false)).toBeNull();
  });

  it("trade가 아닌 노드는 mode가 있어도 무관하다", () => {
    expect(ownerOnlyNodeReason("some_filter", { mode: "실테스트" }, false)).toBeNull();
  });
});

// ── 실행 전 검증 ───────────────────────────────────────────────────────────

describe("validatePipelineForRun — 거래 평면 노드", () => {
  it("멤버의 실테스트 노드는 빨간 노드가 된다", () => {
    const { nodes, edges } = graph("실테스트");
    const issues = validatePipelineForRun(nodes, edges, LIBRARY, { isOwner: false });
    expect(issues.map((i) => i.nodeId)).toEqual(["tr"]);
    expect(issues[0].reason).toContain("소유자");
  });

  it("멤버의 백테스트 노드는 아무 문제가 없다", () => {
    const { nodes, edges } = graph("백테스트");
    expect(validatePipelineForRun(nodes, edges, LIBRARY, { isOwner: false })).toEqual([]);
  });

  it("소유자의 실테스트 노드는 아무 문제가 없다", () => {
    const { nodes, edges } = graph("실테스트");
    expect(validatePipelineForRun(nodes, edges, LIBRARY, { isOwner: true })).toEqual([]);
  });

  it("옵션을 생략하면 소유자로 본다 — 기존 호출을 조용히 막지 않는다", () => {
    const { nodes, edges } = graph("실테스트");
    expect(validatePipelineForRun(nodes, edges, LIBRARY)).toEqual([]);
  });
});

// ── 파라미터 패널 (숨김이 아니라 비활성 + 사유) ────────────────────────────

function renderTradePanel(mode: string, isOwner: boolean) {
  const data: CanvasNodeData = {
    label: "Trade",
    type: "trade",
    category: "meta",
    params: { mode },
  };
  render(
    <ParameterPanel
      library={LIBRARY}
      selectedNodeId="tr"
      selectedData={data}
      onParamChange={() => {}}
      onDeleteNode={() => {}}
      onToggleBypass={() => {}}
      isOwner={isOwner}
    />,
  );
}

describe("ParameterPanel — Trade mode 선택지", () => {
  it("멤버에게 실테스트·실운영은 보이되 비활성이다", () => {
    renderTradePanel("백테스트", false);
    for (const mode of ORDER_PLACING_TRADE_MODES) {
      const option = screen.getByRole("option", { name: new RegExp(mode) });
      expect(option).toBeDisabled();
    }
    // 존재를 지우지 않는다 — 왜 못 쓰는지 알아야 한다.
    expect(screen.getByRole("option", { name: /백테스트/ })).toBeEnabled();
  });

  it("멤버가 실테스트 노드를 열면 사유가 보인다", () => {
    renderTradePanel("실테스트", false);
    expect(screen.getByText(/소유자 계정만 실행할 수 있습니다/)).toBeTruthy();
  });

  it("소유자에게는 모든 선택지가 활성이고 사유도 없다", () => {
    renderTradePanel("실테스트", true);
    for (const mode of ["백테스트", ...ORDER_PLACING_TRADE_MODES]) {
      expect(screen.getByRole("option", { name: mode })).toBeEnabled();
    }
    expect(screen.queryByText(/소유자 계정만/)).toBeNull();
  });

  it("기본값은 소유자 — prop을 잊어도 소유자를 막지 않는다", () => {
    renderTradePanel("실테스트", true);
    expect(screen.queryByText(/소유자 계정만/)).toBeNull();
  });
});
