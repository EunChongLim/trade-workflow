import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import { ParameterPanel } from "./ParameterPanel";
import type { NodeCategory, NodeMeta } from "./types";

const LIBRARY: NodeMeta[] = [
  {
    type: "type_filter",
    category: "filter",
    display_name: "박스권 돌파",
    description: "",
    params_schema: { type: "object", properties: {} },
  },
  {
    type: "type_source",
    category: "source",
    display_name: "전체 시장",
    description: "",
    params_schema: { type: "object", properties: {} },
  },
];

function makeData(
  category: NodeCategory,
  disabled = false,
): CanvasNodeData {
  return {
    label: category === "source" ? "전체 시장" : "박스권 돌파",
    type: `type_${category}`,
    category,
    params: {},
    disabled,
  };
}

function renderPanel(
  data: CanvasNodeData,
  overrides: Partial<Parameters<typeof ParameterPanel>[0]> = {},
) {
  const onToggleBypass = vi.fn();
  render(
    <ParameterPanel
      library={LIBRARY}
      selectedNodeId="n1"
      selectedData={data}
      onParamChange={vi.fn()}
      onDeleteNode={vi.fn()}
      onToggleBypass={onToggleBypass}
      {...overrides}
    />,
  );
  return { onToggleBypass };
}

describe("ParameterPanel — 우회(bypass) 토글", () => {
  // 지우지 않고 층을 빼는 통제 변인 관리 장치 (.scratch/product-benchmark/issues/07 D항).
  it("허용 카테고리는 토글이 살아 있고 켜면 노드 id와 함께 알린다", () => {
    const { onToggleBypass } = renderPanel(makeData("filter"));
    const toggle = screen.getByLabelText("우회");
    expect(toggle).toBeEnabled();
    expect(toggle).not.toBeChecked();

    fireEvent.click(toggle);
    expect(onToggleBypass).toHaveBeenCalledWith("n1", true);
  });

  it("우회 중이면 배너와 [해제]를 보여주고, 해제는 다시 활성으로 되돌린다", () => {
    const { onToggleBypass } = renderPanel(makeData("filter", true));
    expect(
      screen.getByText(/이 노드는 우회 상태입니다/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "해제" }));
    expect(onToggleBypass).toHaveBeenCalledWith("n1", false);
  });

  it("우회 금지 카테고리(source)는 토글을 비활성 + 이유 툴팁", () => {
    renderPanel(makeData("source"));
    const toggle = screen.getByLabelText("우회");
    expect(toggle).toBeDisabled();
    expect(toggle.getAttribute("title")).toMatch(/통과시킬/);
  });

  it("read-only 워크스페이스에서는 토글을 잠근다", () => {
    renderPanel(makeData("filter"), { readOnly: true });
    expect(screen.getByLabelText("우회")).toBeDisabled();
  });

  it("우회 아님이 기본 — 옛 노드 데이터(disabled 없음)도 안전", () => {
    const legacy = makeData("filter");
    delete legacy.disabled;
    renderPanel(legacy);
    expect(screen.getByLabelText("우회")).not.toBeChecked();
    expect(screen.queryByText(/이 노드는 우회 상태입니다/)).toBeNull();
  });
});
