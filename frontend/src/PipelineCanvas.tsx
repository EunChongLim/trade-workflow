import { useCallback, useMemo, useRef, type DragEvent } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  addEdge,
  useNodesState,
  useEdgesState,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeTypes,
  type OnSelectionChangeParams,
} from "@xyflow/react";

import { CanvasNode, type CanvasNodeData } from "./CanvasNode";
import { NODE_MIME } from "./LibraryPanel";
import type { NodeMeta } from "./types";

export interface PipelineCanvasProps {
  library: NodeMeta[];
  onSelectionChange: (selectedId: string | null) => void;
}

export interface CanvasState {
  nodes: Node[];
  edges: Edge[];
}

let _nodeIdCounter = 0;
function nextNodeId(type: string): string {
  _nodeIdCounter += 1;
  return `${type}-${_nodeIdCounter}`;
}

export function PipelineCanvas({ library, onSelectionChange }: PipelineCanvasProps) {
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const { screenToFlowPosition } = useReactFlow();

  const libraryByType = useMemo(() => {
    const m = new Map<string, NodeMeta>();
    for (const node of library) m.set(node.type, node);
    return m;
  }, [library]);

  const nodeTypes = useMemo<NodeTypes>(
    () => ({ swingNode: CanvasNode }),
    [],
  );

  const handleConnect = useCallback(
    (params: Connection) => setEdges((eds) => addEdge(params, eds)),
    [setEdges],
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
      const newNode: Node<CanvasNodeData> = {
        id: nextNodeId(nodeType),
        type: "swingNode",
        position,
        data: {
          label: meta.display_name,
          type: meta.type,
          category: meta.category,
        },
      };
      setNodes((nds) => nds.concat(newNode));
    },
    [libraryByType, screenToFlowPosition, setNodes],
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
        onConnect={handleConnect}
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
