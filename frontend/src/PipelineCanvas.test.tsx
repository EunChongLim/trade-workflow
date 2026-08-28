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

  // 연구실 거울 등 읽기전용 캔버스에는 라이브러리도 없고 편집도 안 되므로,
  // 편집용 안내(끌어다 놓기·더블클릭·단축키)가 나오면 거짓말이 된다.
  it("읽기전용 빈 캔버스에는 편집 안내 대신 거울용 문구를 보여준다", () => {
    renderCanvas({ readOnly: true });
    expect(screen.queryByText(/캔버스를 더블클릭해 추가하세요/)).toBeNull();
    expect(screen.queryByText("단축키는", { exact: false })).toBeNull();
    expect(
      screen.getByText(/아직 노드가 없습니다/),
    ).toBeInTheDocument();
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
