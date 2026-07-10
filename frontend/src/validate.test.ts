import type { Edge, Node } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import type { NodeCategory, NodeMeta } from "./types";
import {
  isConnectionAllowed,
  isEmptyParamValue,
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
