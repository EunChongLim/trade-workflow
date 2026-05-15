import {
  forwardRef,
  useCallback,
  useImperativeHandle,
  useMemo,
  useRef,
  type DragEvent,
} from "react";
import {
  ReactFlow,
  Background,
  Controls,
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
import { defaultParamsFromSchema } from "./schema-utils";
import type { NodeMeta, NodeRunStatus } from "./types";

export interface PipelineCanvasProps {
  library: NodeMeta[];
  nodes: Node[];
  edges: Edge[];
  nodeStatus: Record<string, NodeRunStatus>;
  onNodesChange: OnNodesChange<Node>;
  onEdgesChange: OnEdgesChange<Edge>;
  onAddNode: (node: Node<CanvasNodeData>) => void;
  onConnect: (edge: Edge) => void;
  onSelectionChange: (selectedId: string | null) => void;
}

export interface PipelineCanvasHandle {
  focusNode(nodeId: string): void;
}

let _nodeIdCounter = 0;
function nextNodeId(type: string): string {
  _nodeIdCounter += 1;
  return `${type}-${_nodeIdCounter}`;
}

export const PipelineCanvas = forwardRef<PipelineCanvasHandle, PipelineCanvasProps>(
  function PipelineCanvas(
    {
      library,
      nodes,
      edges,
      nodeStatus,
      onNodesChange,
      onEdgesChange,
      onAddNode,
      onConnect,
      onSelectionChange,
    },
    ref,
  ) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const reactFlow = useReactFlow();
  const { screenToFlowPosition } = reactFlow;

  useImperativeHandle(
    ref,
    () => ({
      focusNode(nodeId: string) {
        const node = nodes.find((n) => n.id === nodeId);
        if (!node) return;
        const w = (node.width ?? node.measured?.width ?? 140) as number;
        const h = (node.height ?? node.measured?.height ?? 60) as number;
        reactFlow.setCenter(
          node.position.x + w / 2,
          node.position.y + h / 2,
          { zoom: 1.2, duration: 400 },
        );
      },
    }),
    [nodes, reactFlow],
  );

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

  const nodesWithStatus = useMemo(
    () =>
      nodes.map((n) => {
        const status = nodeStatus[n.id];
        const data = n.data as CanvasNodeData;
        if (data.status === status) return n;
        return { ...n, data: { ...data, status } };
      }),
    [nodes, nodeStatus],
  );

  return (
    <div
      ref={wrapperRef}
      style={{ width: "100%", height: "100%" }}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
    >
      <ReactFlow
        nodes={nodesWithStatus}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={(c) =>
          handleConnect(c as Connection)
        }
        onSelectionChange={handleSelectionChange}
        nodeTypes={nodeTypes}
        deleteKeyCode={["Backspace", "Delete"]}
        connectionRadius={70}
        fitView
      >
        <Background />
        <Controls />
      </ReactFlow>
    </div>
  );
  },
);

