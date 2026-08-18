import { useEffect, useMemo, useState, type DragEvent } from "react";

import styles from "./LibraryPanel.module.css";
import { getNodes } from "./api";
import { CATEGORY_LABEL, CATEGORY_ORDER } from "./node-categories";
import { groupNodesByCategory } from "./node-search";
import { NodeInfoModal } from "./NodeInfoModal";
import type { NodeMeta } from "./types";

export const NODE_MIME = "application/x-swing-trader-node-type";

export function LibraryPanel() {
  const [nodes, setNodes] = useState<NodeMeta[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [infoNode, setInfoNode] = useState<NodeMeta | null>(null);
  // 노드 43종(filter만 20종) — 검색 없이는 스크롤로만 찾아야 한다.
  const [query, setQuery] = useState("");

  useEffect(() => {
    getNodes()
      .then(setNodes)
      .catch((e: Error) => setError(e.message));
  }, []);

  const groups = useMemo(
    () => groupNodesByCategory(nodes, query, CATEGORY_ORDER),
    [nodes, query],
  );

  if (error) {
    return (
      <div className={styles.panel}>
        <p className={styles.error}>라이브러리 로드 실패: {error}</p>
      </div>
    );
  }

  const searching = query.trim() !== "";

  return (
    <div className={styles.panel}>
      <div className={styles.searchBar}>
        <input
          type="search"
          className={styles.searchInput}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              setQuery("");
            }
          }}
          placeholder="노드 검색 — 이름·타입·설명"
          aria-label="노드 검색"
        />
      </div>
      {searching && groups.length === 0 && (
        <p className={styles.noMatch}>검색 결과 없음 (Esc로 비우기)</p>
      )}
      {groups.map(({ category, items, total }) => (
        <section key={category} className={styles.section}>
          <h3 className={styles.categoryTitle}>
            {CATEGORY_LABEL[category as keyof typeof CATEGORY_LABEL] ?? category}
            {searching ? ` (${items.length}/${total})` : ""}
          </h3>
          {items.map((node) => (
            <NodeCard
              key={node.type}
              node={node}
              onOpenInfo={() => setInfoNode(node)}
            />
          ))}
        </section>
      ))}
      <NodeInfoModal node={infoNode} onClose={() => setInfoNode(null)} />
    </div>
  );
}

function NodeCard({
  node,
  onOpenInfo,
}: {
  node: NodeMeta;
  onOpenInfo: () => void;
}) {
  const handleDragStart = (event: DragEvent<HTMLDivElement>) => {
    event.dataTransfer.setData(NODE_MIME, node.type);
    event.dataTransfer.effectAllowed = "copy";
  };

  return (
    <div
      className={`${styles.card} ${styles[`category-${node.category}`]}`}
      draggable
      onDragStart={handleDragStart}
      title={node.type}
    >
      <button
        type="button"
        className={styles.infoButton}
        draggable={false}
        onClick={(e) => {
          e.stopPropagation();
          onOpenInfo();
        }}
        onMouseDown={(e) => e.stopPropagation()}
        onDragStart={(e) => e.preventDefault()}
        aria-label={`${node.display_name} 설명 보기`}
        title="설명·파라미터 보기"
      >
        ?
      </button>
      <div className={styles.cardName}>{node.display_name}</div>
      <div className={styles.cardType}>{node.type}</div>
    </div>
  );
}

