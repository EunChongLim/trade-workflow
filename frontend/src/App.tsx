import { ReactFlow, Background, Controls } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import styles from "./App.module.css";
import { LibraryPanel } from "./LibraryPanel";

export default function App() {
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
        <ReactFlow nodes={[]} edges={[]} fitView>
          <Background />
          <Controls />
        </ReactFlow>
      </main>

      <aside className={styles.sidebar}>
        <div style={{ padding: 12 }}>
          <h2 className={styles.sectionTitle}>파라미터</h2>
          <p className={styles.emptyState}>노드를 선택하세요</p>
        </div>
      </aside>
    </div>
  );
}
