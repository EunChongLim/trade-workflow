import { useEffect, useState } from "react";
import { ReactFlowProvider } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import styles from "./App.module.css";
import { getNodes } from "./api";
import { LibraryPanel } from "./LibraryPanel";
import { PipelineCanvas } from "./PipelineCanvas";
import type { NodeMeta } from "./types";

export default function App() {
  const [library, setLibrary] = useState<NodeMeta[]>([]);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  useEffect(() => {
    getNodes()
      .then(setLibrary)
      .catch((e: Error) => setLibraryError(e.message));
  }, []);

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
              onSelectionChange={setSelectedId}
            />
          </ReactFlowProvider>
        )}
      </main>

      <aside className={styles.sidebar}>
        <div style={{ padding: 12 }}>
          <h2 className={styles.sectionTitle}>파라미터</h2>
          <p className={styles.emptyState}>
            {selectedId ? `선택: ${selectedId}` : "노드를 선택하세요"}
          </p>
        </div>
      </aside>
    </div>
  );
}
