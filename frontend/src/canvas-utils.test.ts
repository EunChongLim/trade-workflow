import { describe, expect, it } from "vitest";
import type { Edge, Node } from "@xyflow/react";

import { cloneSubgraph, edgeId, nextNodeId } from "./canvas-utils";
import type { CanvasNodeData } from "./CanvasNode";

describe("nextNodeId", () => {
  // ID 충돌 실결함 수리 (.scratch/streamsets-ux/issues/02):
  // 모듈 전역 카운터는 페이지 로드마다 0에서 시작해, draft/워크스페이스 복원
  // 캔버스에 같은 타입 노드를 추가하면 기존 ID와 충돌했다.
  it("starts at 1 on an empty canvas", () => {
    expect(nextNodeId("trend_filter", [])).toBe("trend_filter-1");
  });

  it("continues past ids restored from draft/workspace", () => {
    expect(nextNodeId("trend_filter", ["trend_filter-2"])).toBe(
      "trend_filter-3",
    );
    expect(nextNodeId("trend_filter", ["trend_filter-1", "trend_filter-7"])).toBe(
      "trend_filter-8",
    );
  });

  it("ignores other types and non-numeric suffixes", () => {
    expect(nextNodeId("box", ["box-abc", "trend-9", "box-1"])).toBe("box-2");
  });

  it("does not confuse types sharing a prefix", () => {
    // "box_breakout-5"는 "box" 타입의 suffix가 아니다
    expect(nextNodeId("box", ["box_breakout-5"])).toBe("box-1");
  });
});

describe("edgeId", () => {
  // 연결 생성(PipelineCanvas)과 복제(cloneSubgraph)가 같은 규칙을 쓴다.
  it("같은 연결이면 같은 ID — 타임스탬프에 흔들리지 않는다", () => {
    expect(edgeId("a", "b")).toBe("e-a-b");
    expect(edgeId("a", "b")).toBe(edgeId("a", "b"));
  });

  it("방향이 다르면 다른 ID", () => {
    expect(edgeId("a", "b")).not.toBe(edgeId("b", "a"));
  });

  it("핸들이 있으면 ID에 반영한다 (같은 노드쌍 다중 연결 구분)", () => {
    expect(edgeId("a", "b", "out1", "in2")).toBe("e-a:out1-b:in2");
    expect(edgeId("a", "b", "out1")).not.toBe(edgeId("a", "b", "out2"));
  });

  it("핸들 null/undefined는 없는 것과 같다", () => {
    expect(edgeId("a", "b", null, undefined)).toBe("e-a-b");
  });
});

function n(
  id: string,
  type: string,
  x: number,
  y: number,
  params: Record<string, unknown> = {},
): Node {
  return {
    id,
    type: "swingNode",
    position: { x, y },
    data: { label: type, type, category: "filter", params } as CanvasNodeData,
  } as Node;
}

function e(source: string, target: string): Edge {
  return { id: `e-${source}-${target}-1`, source, target };
}

describe("cloneSubgraph", () => {
  const graph = {
    nodes: [
      n("box-1", "box", 0, 0, { period: 20, tags: ["a"] }),
      n("box-2", "box", 100, 0),
      n("trend-1", "trend", 200, 0),
    ],
    edges: [e("box-1", "box-2"), e("box-2", "trend-1")],
  };

  it("선택 노드를 +40px 오프셋으로 복제하고 ID를 기존 채번 로직으로 재발급한다", () => {
    const out = cloneSubgraph(graph, ["box-1"], { x: 40, y: 40 });
    expect(out.nodes).toHaveLength(1);
    expect(out.nodes[0].id).toBe("box-3"); // box-1/box-2 다음 번호
    expect(out.nodes[0].position).toEqual({ x: 40, y: 40 });
  });

  it("파라미터 값을 승계하되 원본과 객체를 공유하지 않는다", () => {
    const out = cloneSubgraph(graph, ["box-1"], { x: 40, y: 40 });
    const copied = out.nodes[0].data as CanvasNodeData;
    expect(copied.params).toEqual({ period: 20, tags: ["a"] });
    (copied.params.tags as string[]).push("b");
    const original = graph.nodes[0].data as CanvasNodeData;
    expect(original.params.tags).toEqual(["a"]); // 원본 불변
  });

  it("선택 노드 '사이의' 엣지만 복제한다", () => {
    const out = cloneSubgraph(graph, ["box-1", "box-2"], { x: 40, y: 40 });
    expect(out.nodes.map((x) => x.id)).toEqual(["box-3", "box-4"]);
    expect(out.edges).toHaveLength(1);
    expect(out.edges[0].source).toBe("box-3");
    expect(out.edges[0].target).toBe("box-4");
  });

  it("선택 밖으로 나가는 엣지는 복제하지 않는다", () => {
    const out = cloneSubgraph(graph, ["box-2"], { x: 40, y: 40 });
    expect(out.edges).toEqual([]);
  });

  it("복제된 노드끼리 ID가 충돌하지 않는다 (같은 타입 다중 선택)", () => {
    const out = cloneSubgraph(graph, ["box-1", "box-2"], { x: 40, y: 40 });
    const ids = out.nodes.map((x) => x.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("존재하지 않는 선택 ID는 무시한다", () => {
    const out = cloneSubgraph(graph, ["ghost-1"], { x: 40, y: 40 });
    expect(out).toEqual({ nodes: [], edges: [] });
  });

  it("복제본은 선택 상태로, 원본 선택 플래그는 승계하지 않는다", () => {
    const out = cloneSubgraph(graph, ["box-1"], { x: 40, y: 40 });
    expect(out.nodes[0].selected).toBe(true);
  });
});
