/** 실주문 경고가 **화면에** 붙는지 (감사 마찰 #3).
 *
 *  `live-order.test.ts`가 판정을 고정한다면, 여기서는 그 판정이 실제 컴포넌트
 *  렌더까지 도달하는지를 본다 — 캔버스 노드와 파라미터 패널 두 자리다.
 *  감사가 실측한 실패는 "판정이 없다"가 아니라 "화면이 같다"였다.
 */

import { ReactFlowProvider } from "@xyflow/react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CanvasNode, type CanvasNodeData } from "./CanvasNode";
import { ParameterPanel } from "./ParameterPanel";
import type { NodeMeta } from "./types";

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

function tradeData(mode: string, disabled = false): CanvasNodeData {
  return {
    label: "Trade",
    type: "trade",
    category: "meta",
    params: { mode, max_positions: 3 },
    disabled,
  };
}

/** NodeProps의 나머지 필드(id·positionAbsolute·zIndex…)는 이 컴포넌트가 읽지
 *  않는다. 테스트가 React Flow 내부 타입을 통째로 흉내 내면 그 타입이 바뀔
 *  때마다 깨지므로, 실제로 읽는 두 필드만 넘긴다. */
const asNodeProps = (data: CanvasNodeData) =>
  ({ data, selected: false }) as unknown as Parameters<typeof CanvasNode>[0];

function renderNode(data: CanvasNodeData) {
  render(
    <ReactFlowProvider>
      <CanvasNode {...asNodeProps(data)} />
    </ReactFlowProvider>,
  );
}

function renderPanel(data: CanvasNodeData) {
  render(
    <ParameterPanel
      library={[TRADE_META]}
      selectedNodeId="tr"
      selectedData={data}
      onParamChange={vi.fn()}
      onDeleteNode={vi.fn()}
      onToggleBypass={vi.fn()}
    />,
  );
}

describe("캔버스 노드", () => {
  it("실테스트면 노드 안에 '실주문' 머리띠가 붙는다", () => {
    renderNode(tradeData("실테스트"));
    expect(screen.getByLabelText("실주문 노드").textContent).toContain(
      "실테스트",
    );
  });

  it("백테스트면 머리띠가 없다 — 분석 평면은 그대로", () => {
    renderNode(tradeData("백테스트"));
    expect(screen.queryByLabelText("실주문 노드")).toBeNull();
  });

  it("우회 중이면 주문이 나가지 않으므로 머리띠도 없다", () => {
    renderNode(tradeData("실테스트", true));
    expect(screen.queryByLabelText("실주문 노드")).toBeNull();
  });
});

describe("파라미터 패널", () => {
  it("실테스트면 어느 계좌로 주문이 나가는지 적힌 배너가 뜬다", () => {
    renderPanel(tradeData("실테스트"));
    const note = screen.getByRole("note");
    expect(note.textContent).toContain("시뮬레이션이 아닙니다");
    expect(note.textContent).toContain("KIS 모의계좌");
  });

  it("실운영은 실계좌라고 적는다", () => {
    renderPanel(tradeData("실운영"));
    expect(screen.getByRole("note").textContent).toContain("실계좌");
  });

  it("백테스트에는 배너가 없다", () => {
    renderPanel(tradeData("백테스트"));
    expect(screen.queryByRole("note")).toBeNull();
  });
});
