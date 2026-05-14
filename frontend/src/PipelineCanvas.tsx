import { useCallback, useMemo, useRef, type DragEvent } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  addEdge,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeTypes,
  type OnNodesChange,
  type OnEdgesChange,
  type OnSelectionChangeParams,
} from "@xyflow/react";

import { CanvasNode, type CanvasNodeData } from "./CanvasNode";
import { NODE_MIME } from "./LibraryPanel";
import { defaultParamsFromSchema } from "./ParameterPanel";
import type { NodeMeta } from "./types";

export interface PipelineCanvasProps {
  library: NodeMeta[];
  nodes: Node[];
  edges: Edge[];
  onNodesChange: OnNodesChange<Node>;
  onEdgesChange: OnEdgesChange<Edge>;
  onAddNode: (node: Node<CanvasNodeData>) => void;
  onConnect: (edge: Edge) => void;
  onSelectionChange: (selectedId: string | null) => void;
}

let _nodeIdCounter = 0;
function nextNodeId(type: string): string {
  _nodeIdCounter += 1;
  return `${type}-${_nodeIdCounter}`;
}

export function PipelineCanvas({
  library,
  nodes,
  edges,
  onNodesChange,
  onEdgesChange,
  onAddNode,
  onConnect,
  onSelectionChange,
}: PipelineCanvasProps) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const { screenToFlowPosition } = useReactFlow();

  const libraryByType = useMemo(() => {
    const m = new Map<string, NodeMeta>();
    for (const node of library) m.set(node.type, node);
    return m;
  }, [library]);

  const nodeTypes = useMemo<NodeTypes>(() => ({ swingNode: CanvasNode }), []);

  const handleConnect = useCallback(
    (params: Connection) => {
      const id = `e-${params.source}-${params.target}-${Date.now()}`;
      onConnect({ ...params, id });
    },
    [onConnect],
  );

  const handleDragOver = useCallback((event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }, []);

  const handleDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      const nodeType = event.dataTransfer.getData(NODE_MIME);
      if (!nodeType) return;
      const meta = libraryByType.get(nodeType);
      if (!meta) return;
      const position = screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      });
      onAddNode({
        id: nextNodeId(nodeType),
        type: "swingNode",
        position,
        data: {
          label: meta.display_name,
          type: meta.type,
          category: meta.category,
          params: defaultParamsFromSchema(meta.params_schema),
        },
      });
    },
    [libraryByType, screenToFlowPosition, onAddNode],
  );

  const handleSelectionChange = useCallback(
    (params: OnSelectionChangeParams) => {
      const first = params.nodes[0];
      onSelectionChange(first ? first.id : null);
    },
    [onSelectionChange],
  );

  return (
    <div
      ref={wrapperRef}
      style={{ width: "100%", height: "100%" }}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={(c) =>
          handleConnect(c as Connection)
        }
        onSelectionChange={handleSelectionChange}
        nodeTypes={nodeTypes}
        fitView
      >
        <Background />
        <Controls />
      </ReactFlow>
    </div>
  );
}

// Pipeline 그래프 → 백엔드 PipelineSpec 변환
export { addEdge };
