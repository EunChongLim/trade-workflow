import { useCallback, useEffect, useMemo, useState } from "react";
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
import { getNodes } from "./api";
import type { CanvasNodeData } from "./CanvasNode";
import { LibraryPanel } from "./LibraryPanel";
import { ParameterPanel } from "./ParameterPanel";
import { PipelineCanvas } from "./PipelineCanvas";
import type { NodeMeta } from "./types";

export default function App() {
  const [library, setLibrary] = useState<NodeMeta[]>([]);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [nodes, setNodes] = useState<Node[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  useEffect(() => {
    getNodes()
      .then(setLibrary)
      .catch((e: Error) => setLibraryError(e.message));
  }, []);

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

  const selectedData = useMemo<CanvasNodeData | null>(() => {
    if (!selectedId) return null;
    const node = nodes.find((n) => n.id === selectedId);
    return node ? (node.data as CanvasNodeData) : null;
  }, [nodes, selectedId]);

  return (
    <div className={styles.layout}>
      <header className={styles.header}>
        <h1 className={styles.title}>swing-trader</h1>
        <div className={styles.headerActions}>
          <button className={styles.runButton} disabled>
            실행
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
        <ParameterPanel
          library={library}
          selectedNodeId={selectedId}
          selectedData={selectedData}
          onParamChange={onParamChange}
        />
      </aside>
    </div>
  );
}
