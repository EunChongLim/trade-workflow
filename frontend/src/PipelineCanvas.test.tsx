import { render, screen } from "@testing-library/react";
import { ReactFlowProvider } from "@xyflow/react";
import { describe, expect, it, vi } from "vitest";

import { PipelineCanvas } from "./PipelineCanvas";
import type { NodeMeta } from "./types";

const LIBRARY: NodeMeta[] = [
  {
    type: "universe",
    display_name: "전체 시장",
    category: "source",
    description: "",
    params_schema: {},
  },
];

function renderCanvas(props: Partial<Parameters<typeof PipelineCanvas>[0]> = {}) {
  return render(
    <ReactFlowProvider>
      <PipelineCanvas
        library={LIBRARY}
        nodes={[]}
        edges={[]}
        nodeStatus={{}}
        onNodesChange={vi.fn()}
        onEdgesChange={vi.fn()}
        onAddNode={vi.fn()}
        onConnect={vi.fn()}
        onSelectionChange={vi.fn()}
        {...props}
      />
    </ReactFlowProvider>,
  );
}

describe("PipelineCanvas", () => {
  // 렌더 스모크 — 미니맵·빈 캔버스 안내 등 신규 요소가 실제로 마운트되는지.
  it("빈 캔버스에 안내 문구와 단축키 힌트를 보여준다", () => {
    renderCanvas();
    expect(screen.getByText(/캔버스를 더블클릭해 추가하세요/)).toBeInTheDocument();
    expect(screen.getByText("단축키는", { exact: false })).toBeInTheDocument();
  });

  it("노드가 있으면 안내 문구를 감춘다", () => {
    renderCanvas({
      nodes: [
        {
          id: "universe-1",
          type: "swingNode",
          position: { x: 0, y: 0 },
          data: {
            label: "전체 시장",
            type: "universe",
            category: "source",
            params: {},
          },
        },
      ],
    });
    expect(screen.queryByText(/캔버스를 더블클릭해 추가하세요/)).toBeNull();
  });
});
