import {
  forwardRef,
  useCallback,
  useEffect,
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
  useUpdateNodeInternals,
  type Connection,
  type Edge,
  type Node,
  type NodeTypes,
  type OnNodesChange,
  type OnEdgesChange,
  type OnSelectionChangeParams,
} from "@xyflow/react";

import { CanvasNode, type CanvasNodeData } from "./CanvasNode";
import { nextNodeId } from "./canvas-utils";
import { NODE_MIME } from "./LibraryPanel";
import { defaultParamsFromSchema } from "./schema-utils";
import type { NodeMeta, NodeRunStatus } from "./types";
import { isConnectionAllowed } from "./validate";

export interface PipelineCanvasProps {
  library: NodeMeta[];
  nodes: Node[];
  edges: Edge[];
  nodeStatus: Record<string, NodeRunStatus>;
  /** 마지막 실행에서 노드별 통과 행(종목) 수 — done 배지 옆 'N건' 표시. */
  nodeRows?: Record<string, number>;
  /** 편집 중 구조 검증 위반 — 노드별 사유. 실행 상태와 분리된 조용한 경고 채널. */
  nodeWarnings?: Record<string, string>;
  onNodesChange: OnNodesChange<Node>;
  onEdgesChange: OnEdgesChange<Edge>;
  onAddNode: (node: Node<CanvasNodeData>) => void;
  onConnect: (edge: Edge) => void;
  onSelectionChange: (selectedId: string | null) => void;
  /** ``claude/*`` 워크스페이스 로드 시 true — 편집 props 비활성 + opacity 0.85
   *  (ADR 0007 결정 4번, .scratch/claude-canvas-sync/issues/02 그릴 3). 실행은 허용. */
  readOnly?: boolean;
}

export interface PipelineCanvasHandle {
  focusNode(nodeId: string): void;
  fitView(): void;
}

export const PipelineCanvas = forwardRef<PipelineCanvasHandle, PipelineCanvasProps>(
  function PipelineCanvas(
    {
      library,
      nodes,
      edges,
      nodeStatus,
      nodeRows,
      nodeWarnings,
      onNodesChange,
      onEdgesChange,
      onAddNode,
      onConnect,
      onSelectionChange,
      readOnly = false,
    },
    ref,
  ) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const reactFlow = useReactFlow();
  const { screenToFlowPosition } = reactFlow;
  const updateNodeInternals = useUpdateNodeInternals();

  // localStorage에서 복원된 노드는 React Flow가 핸들 bounds를 수동
  // 측정하지 않으면(복원 시 알려진 RF 이슈) 연결된 엣지가 그려지지 않는다.
  // 복원 엣지가 들어온 직후 노드 내부값을 강제 갱신해 즉시 렌더되게 한다.
  const edgeCount = edges.length;
  useEffect(() => {
    if (edgeCount === 0) return;
    const t = setTimeout(() => {
      for (const n of reactFlow.getNodes()) updateNodeInternals(n.id);
    }, 0);
    return () => clearTimeout(t);
  }, [edgeCount, reactFlow, updateNodeInternals]);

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
      fitView() {
        void reactFlow.fitView({ duration: 300 });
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

  const handleDragOver = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      if (readOnly) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
    },
    [readOnly],
  );

  const handleDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      if (readOnly) return;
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
        // 복원된 캔버스의 기존 ID와 충돌하지 않도록 현재 그래프 기준으로 생성
        id: nextNodeId(nodeType, nodes.map((n) => n.id)),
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
    [libraryByType, screenToFlowPosition, onAddNode, readOnly, nodes],
  );

  const checkConnection = useCallback(
    (c: Connection | Edge) => isConnectionAllowed(c, nodes, edges),
    [nodes, edges],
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
        const rowCount = nodeRows?.[n.id];
        const warning = nodeWarnings?.[n.id];
        const data = n.data as CanvasNodeData;
        if (
          data.status === status &&
          data.rowCount === rowCount &&
          data.warning === warning
        )
          return n;
        return { ...n, data: { ...data, status, rowCount, warning } };
      }),
    [nodes, nodeStatus, nodeRows, nodeWarnings],
  );

  return (
    <div
      ref={wrapperRef}
      style={{
        width: "100%",
        height: "100%",
        opacity: readOnly ? 0.85 : 1,
      }}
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
        isValidConnection={checkConnection}
        onSelectionChange={handleSelectionChange}
        nodeTypes={nodeTypes}
        deleteKeyCode={readOnly ? null : ["Backspace", "Delete"]}
        nodesDraggable={!readOnly}
        nodesConnectable={!readOnly}
        edgesReconnectable={!readOnly}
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

