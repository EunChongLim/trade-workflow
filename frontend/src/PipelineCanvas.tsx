import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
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
import { edgeId, nextNodeId } from "./canvas-utils";
import { NODE_MIME } from "./LibraryPanel";
import { categoryColorVar } from "./node-categories";
import { NodeSearchPopover } from "./NodeSearchPopover";
import styles from "./PipelineCanvas.module.css";
import { defaultParamsFromSchema } from "./schema-utils";
import { FALLBACK_NEUTRAL, readToken, useResolvedTheme } from "./theme";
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
  /** 실행 중 — 더블클릭 노드 추가 등 신규 편집 조작 비활성. */
  running?: boolean;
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
      running = false,
    },
    ref,
  ) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  // 미니맵은 CSS 변수를 못 쓴다 — 테마가 바뀌면 다시 마운트해 색을 새로 읽는다.
  const theme = useResolvedTheme();
  // 실행 중·read-only에서는 신규 편집 조작(더블클릭 추가)을 전부 막는다.
  const canEdit = !readOnly && !running;
  // 더블클릭 노드 추가 팝오버 — 화면 좌표(팝오버 위치)와 flow 좌표(생성 위치).
  const [addPopover, setAddPopover] = useState<{
    screenX: number;
    screenY: number;
    flowX: number;
    flowY: number;
  } | null>(null);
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
      const id = edgeId(
        params.source,
        params.target,
        params.sourceHandle,
        params.targetHandle,
      );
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

  // 드롭·더블클릭 팝오버 공통 — 주어진 flow 좌표에 노드를 만든다.
  const addNodeAt = useCallback(
    (meta: NodeMeta, position: { x: number; y: number }) => {
      onAddNode({
        // 복원된 캔버스의 기존 ID와 충돌하지 않도록 현재 그래프 기준으로 생성
        id: nextNodeId(meta.type, nodes.map((n) => n.id)),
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
    [onAddNode, nodes],
  );

  const handleDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      if (readOnly) return;
      event.preventDefault();
      const nodeType = event.dataTransfer.getData(NODE_MIME);
      if (!nodeType) return;
      const meta = libraryByType.get(nodeType);
      if (!meta) return;
      addNodeAt(
        meta,
        screenToFlowPosition({ x: event.clientX, y: event.clientY }),
      );
    },
    [libraryByType, screenToFlowPosition, addNodeAt, readOnly],
  );

  // 빈 캔버스(pane) 더블클릭 → 그 자리에 검색 팝오버. 노드/엣지/패널 위
  // 더블클릭은 무시한다 (target이 pane일 때만).
  const handleDoubleClick = useCallback(
    (event: ReactMouseEvent<HTMLDivElement>) => {
      if (!canEdit) return;
      const target = event.target as HTMLElement;
      if (!target.classList?.contains("react-flow__pane")) return;
      const flow = screenToFlowPosition({ x: event.clientX, y: event.clientY });
      setAddPopover({
        screenX: event.clientX,
        screenY: event.clientY,
        flowX: flow.x,
        flowY: flow.y,
      });
    },
    [canEdit, screenToFlowPosition],
  );

  // 실행 시작·read-only 전환 시 열려 있던 추가 팝오버는 닫는다.
  useEffect(() => {
    if (!canEdit) setAddPopover(null);
  }, [canEdit]);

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

  // 우회 노드에 닿는 엣지는 점선 — 흐름이 그 층을 "지나쳐 간다"는 표시
  // (.scratch/product-benchmark/issues/07 D항).
  const edgesWithBypass = useMemo(() => {
    const bypassedIds = new Set(
      nodes
        .filter((n) => (n.data as CanvasNodeData).disabled === true)
        .map((n) => n.id),
    );
    if (bypassedIds.size === 0) return edges;
    return edges.map((e) =>
      bypassedIds.has(e.source) || bypassedIds.has(e.target)
        ? { ...e, style: { ...e.style, strokeDasharray: "6 4", opacity: 0.5 } }
        : e,
    );
  }, [nodes, edges]);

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
      onDoubleClick={handleDoubleClick}
    >
      <ReactFlow
        // React Flow는 자기 스타일시트(@xyflow/react/dist/style.css)를 들고 온다 —
        // 토큰만 바꿔서는 미니맵·컨트롤이 흰 덩어리로 남는다. 우리 테마를 그대로 넘긴다.
        colorMode={theme}
        nodes={nodesWithStatus}
        edges={edgesWithBypass}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={(c) =>
          handleConnect(c as Connection)
        }
        isValidConnection={checkConnection}
        onSelectionChange={handleSelectionChange}
        nodeTypes={nodeTypes}
        // 실행 중에도 삭제가 살아 있으면 undo가 꺼진 상태에서 노드가 영구
        // 삭제된다 — C항이 막으려던 바로 그 사고. 편집 게이트와 일치시킨다.
        deleteKeyCode={canEdit ? ["Backspace", "Delete"] : null}
        nodesDraggable={!readOnly}
        nodesConnectable={!readOnly}
        edgesReconnectable={!readOnly}
        connectionRadius={70}
        // 편집 가능할 때 더블클릭은 '노드 추가'가 된다 — 기본 확대와 충돌하므로 끈다.
        zoomOnDoubleClick={!canEdit}
        fitView
      >
        <Background />
        <Controls />
        {/* key: 테마가 바뀌면 nodeColor를 다시 읽도록 미니맵을 새로 마운트 */}
        <MiniMap key={theme} pannable zoomable nodeColor={miniMapNodeColor} />
      </ReactFlow>
      {nodes.length === 0 && (
        <div className={styles.emptyHint}>
          {readOnly ? (
            // 읽기전용(연구실 거울 등)에는 라이브러리도 편집도 없다 —
            // 편집용 안내를 그대로 내보내면 있지도 않은 조작을 시키게 된다.
            <p className={styles.emptyHintLine}>
              아직 노드가 없습니다 — 스펙이 만들어지면 그래프가 여기에 나타납니다.
            </p>
          ) : (
            <>
              <p className={styles.emptyHintLine}>
                왼쪽 라이브러리에서 노드를 끌어다 놓거나, 캔버스를 더블클릭해 추가하세요.
              </p>
              <p className={styles.emptyHintLine}>단축키는 <kbd>?</kbd></p>
            </>
          )}
        </div>
      )}
      {addPopover && (
        <NodeSearchPopover
          library={library}
          screenX={addPopover.screenX}
          screenY={addPopover.screenY}
          onPick={(meta) => {
            addNodeAt(meta, { x: addPopover.flowX, y: addPopover.flowY });
            setAddPopover(null);
          }}
          onClose={() => setAddPopover(null)}
        />
      )}
    </div>
  );
  },
);

/** 미니맵 노드 색 — 캔버스 카테고리 색 재사용.
 *  MiniMap은 SVG ``fill``에 문자열을 그대로 넣으므로 ``var(--…)``를 쓸 수 없다.
 *  토큰을 지금 값으로 읽어서 넘긴다(테마가 바뀌면 아래 key로 다시 그린다). */
function miniMapNodeColor(node: Node): string {
  const category = (node.data as CanvasNodeData | undefined)?.category ?? "";
  return readToken(categoryColorVar(category), FALLBACK_NEUTRAL);
}

