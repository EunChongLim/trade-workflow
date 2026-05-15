import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ReactFlowProvider,
  addEdge,
  applyEdgeChanges,
  applyNodeChanges,
  type Edge,
  type Node,
  type NodeChange,
  type EdgeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import styles from "./App.module.css";
import { ApiCallError, getNodes, runPipeline } from "./api";
import type { CanvasNodeData } from "./CanvasNode";
import { LibraryPanel } from "./LibraryPanel";
import { ParameterPanel } from "./ParameterPanel";
import { PipelineCanvas } from "./PipelineCanvas";
import { ResultPanel } from "./ResultPanel";
import {
  buildPipelineSpec,
  buildPreviewPipelineSpec,
} from "./pipeline-spec";
import type { NodeMeta, PipelineResult } from "./types";

const RUN_RESULT_STORAGE_KEY = "swing-trader.runResult";
const AUTO_PREVIEW_DEBOUNCE_MS = 500;
// 캔들 차트 등 nested 시계열 컬럼은 sessionStorage 크기 폭증 + 직렬화 비용 ↑.
// 캐시 대상에서 제외 — 새로고침 후 캔들 차트는 재실행 필요.
const STORAGE_EXCLUDED_COLUMNS = new Set(["ohlcv"]);

function stripHeavyColumns(result: PipelineResult): PipelineResult {
  const lightened: Record<string, Record<string, unknown>[]> = {};
  for (const [nodeId, rows] of Object.entries(result.node_results)) {
    lightened[nodeId] = rows.map((row) => {
      const next: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(row)) {
        if (!STORAGE_EXCLUDED_COLUMNS.has(k)) next[k] = v;
      }
      return next;
    });
  }
  return {
    node_results: lightened,
    terminal_node_ids: result.terminal_node_ids,
  };
}

function loadStoredRunResult(): PipelineResult | null {
  try {
    const raw = sessionStorage.getItem(RUN_RESULT_STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as PipelineResult;
  } catch {
    sessionStorage.removeItem(RUN_RESULT_STORAGE_KEY);
    return null;
  }
}

function persistRunResult(result: PipelineResult | null): void {
  if (result === null) {
    sessionStorage.removeItem(RUN_RESULT_STORAGE_KEY);
    return;
  }
  try {
    sessionStorage.setItem(
      RUN_RESULT_STORAGE_KEY,
      JSON.stringify(stripHeavyColumns(result)),
    );
  } catch {
    // 용량 초과 등 — 저장 실패는 silent. 메모리 상태는 그대로 유지.
    sessionStorage.removeItem(RUN_RESULT_STORAGE_KEY);
  }
}

export default function App() {
  const [library, setLibrary] = useState<NodeMeta[]>([]);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [nodes, setNodes] = useState<Node[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [running, setRunning] = useState(false);
  // 전체 실행 결과 (sessionStorage 백업) — 메타 노드 결과는 여기서만 옴
  const [runResult, setRunResult] = useState<PipelineResult | null>(() =>
    loadStoredRunResult(),
  );
  const [runError, setRunError] = useState<string | null>(null);
  // 자동 미리보기 결과 (메타 노드 + 후손 제외, 메모리 only)
  const [previewResult, setPreviewResult] = useState<PipelineResult | null>(null);
  const previewAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    getNodes()
      .then(setLibrary)
      .catch((e: Error) => setLibraryError(e.message));
  }, []);

  // 자동 미리보기 — 그래프 변경 후 500ms 디바운스
  useEffect(() => {
    if (nodes.length === 0) {
      setPreviewResult(null);
      return;
    }
    const handle = setTimeout(async () => {
      // 진행 중인 이전 요청 취소
      previewAbortRef.current?.abort();
      const controller = new AbortController();
      previewAbortRef.current = controller;
      try {
        const spec = buildPreviewPipelineSpec(nodes, edges);
        if (spec.nodes.length === 0) {
          setPreviewResult(null);
          return;
        }
        const result = await runPipeline(spec);
        if (!controller.signal.aborted) {
          setPreviewResult(result);
        }
      } catch {
        // 자동 미리보기 에러는 silent — 그래프가 invalid 상태일 수 있음
      }
    }, AUTO_PREVIEW_DEBOUNCE_MS);
    return () => clearTimeout(handle);
  }, [nodes, edges]);

  // 전체 실행 결과를 sessionStorage에 백업
  useEffect(() => {
    persistRunResult(runResult);
  }, [runResult]);

  const onNodesChange = useCallback(
    (changes: NodeChange<Node>[]) =>
      setNodes((nds) => applyNodeChanges(changes, nds)),
    [],
  );

  const onEdgesChange = useCallback(
    (changes: EdgeChange<Edge>[]) =>
      setEdges((eds) => applyEdgeChanges(changes, eds)),
    [],
  );

  const onAddNode = useCallback(
    (node: Node<CanvasNodeData>) => setNodes((nds) => nds.concat(node)),
    [],
  );

  const onConnect = useCallback(
    (edge: Edge) => setEdges((eds) => addEdge(edge, eds)),
    [],
  );

  const onParamChange = useCallback(
    (nodeId: string, key: string, value: unknown) => {
      setNodes((nds) =>
        nds.map((n) => {
          if (n.id !== nodeId) return n;
          const data = n.data as CanvasNodeData;
          const nextParams = { ...data.params, [key]: value };
          return { ...n, data: { ...data, params: nextParams } };
        }),
      );
    },
    [],
  );

  const onDeleteNode = useCallback((nodeId: string) => {
    setNodes((nds) => nds.filter((n) => n.id !== nodeId));
    setEdges((eds) =>
      eds.filter((e) => e.source !== nodeId && e.target !== nodeId),
    );
    setSelectedId((cur) => (cur === nodeId ? null : cur));
  }, []);

  const selectedData = useMemo<CanvasNodeData | null>(() => {
    if (!selectedId) return null;
    const node = nodes.find((n) => n.id === selectedId);
    return node ? (node.data as CanvasNodeData) : null;
  }, [nodes, selectedId]);

  const onRun = useCallback(async () => {
    setRunning(true);
    setRunError(null);
    try {
      const spec = buildPipelineSpec(nodes, edges);
      const result = await runPipeline(spec);
      setRunResult(result);
    } catch (e) {
      if (e instanceof ApiCallError) {
        const node_id = e.payload.node_id ? ` [${e.payload.node_id}]` : "";
        setRunError(`(${e.status})${node_id} ${e.payload.detail}`);
      } else if (e instanceof Error) {
        setRunError(e.message);
      } else {
        setRunError(String(e));
      }
      setRunResult(null);
    } finally {
      setRunning(false);
    }
  }, [nodes, edges]);

  // 통합 결과 — preview(최신 일반 노드) + runResult(메타 노드 포함 전체)
  // preview 결과를 우선시하되 runResult의 메타 노드 결과는 보존.
  const combinedResult = useMemo<PipelineResult | null>(() => {
    if (!previewResult && !runResult) return null;
    return {
      node_results: {
        ...(runResult?.node_results ?? {}),
        ...(previewResult?.node_results ?? {}),
      },
      terminal_node_ids:
        runResult?.terminal_node_ids ??
        previewResult?.terminal_node_ids ??
        [],
    };
  }, [previewResult, runResult]);

  const canRun = nodes.length > 0 && !running;

  return (
    <div className={styles.layout}>
      <header className={styles.header}>
        <h1 className={styles.title}>swing-trader</h1>
        <div className={styles.headerActions}>
          <button
            className={styles.runButton}
            onClick={onRun}
            disabled={!canRun}
          >
            {running ? "실행 중..." : "전체 실행"}
          </button>
        </div>
      </header>

      <aside className={styles.library}>
        <h2 className={styles.sectionTitle}>노드 라이브러리</h2>
        <LibraryPanel />
      </aside>

      <main className={styles.canvas}>
        {libraryError ? (
          <p style={{ padding: 16, color: "#ff3b30" }}>
            라이브러리 로드 실패: {libraryError}
          </p>
        ) : (
          <ReactFlowProvider>
            <PipelineCanvas
              library={library}
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onAddNode={onAddNode}
              onConnect={onConnect}
              onSelectionChange={setSelectedId}
            />
          </ReactFlowProvider>
        )}
      </main>

      <aside className={styles.sidebar}>
        <div className={styles.sidebarSection}>
          <h2 className={styles.sidebarHeading}>파라미터</h2>
          <ParameterPanel
            library={library}
            selectedNodeId={selectedId}
            selectedData={selectedData}
            onParamChange={onParamChange}
            onDeleteNode={onDeleteNode}
          />
        </div>
        <div className={styles.sidebarSection}>
          <h2 className={styles.sidebarHeading}>결과</h2>
          <ResultPanel
            result={combinedResult}
            error={runError}
            running={running}
            selectedNodeId={selectedId}
          />
        </div>
      </aside>
    </div>
  );
}
