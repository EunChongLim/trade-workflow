import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import type { PipelineSpec } from "./types";

export function buildPipelineSpec(nodes: Node[], edges: Edge[]): PipelineSpec {
  return {
    nodes: nodes.map((n) => {
      const data = n.data as CanvasNodeData;
      return {
        id: n.id,
        type: data.type,
        params: data.params,
      };
    }),
    edges: edges.map((e) => ({
      source: e.source,
      target: e.target,
    })),
  };
}
