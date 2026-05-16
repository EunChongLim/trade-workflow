import { useEffect, useState, type DragEvent } from "react";

import styles from "./LibraryPanel.module.css";
import { getNodes } from "./api";
import type { NodeMeta } from "./types";

export const NODE_MIME = "application/x-swing-trader-node-type";

const CATEGORY_LABEL: Record<string, string> = {
  source: "Source",
  filter: "Filter",
  score: "Score",
  combine: "Combine",
  output: "Output",
  meta: "Meta",
};

const CATEGORY_ORDER = ["source", "filter", "score", "combine", "output", "meta"];

export function LibraryPanel() {
  const [nodes, setNodes] = useState<NodeMeta[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getNodes()
      .then(setNodes)
      .catch((e: Error) => setError(e.message));
  }, []);

  if (error) {
    return <p className={styles.error}>라이브러리 로드 실패: {error}</p>;
  }

  const grouped = groupByCategory(nodes);

  return (
    <div>
      {CATEGORY_ORDER.map((category) => {
        const items = grouped.get(category) ?? [];
        if (items.length === 0) return null;
        return (
          <section key={category} className={styles.section}>
            <h3 className={styles.categoryTitle}>
              {CATEGORY_LABEL[category] ?? category}
            </h3>
            {items.map((node) => (
              <NodeCard key={node.type} node={node} />
            ))}
          </section>
        );
      })}
    </div>
  );
}

function NodeCard({ node }: { node: NodeMeta }) {
  const handleDragStart = (event: DragEvent<HTMLDivElement>) => {
    event.dataTransfer.setData(NODE_MIME, node.type);
    event.dataTransfer.effectAllowed = "copy";
  };

  const summary = node.description.split("\n")[0];

  return (
    <div
      className={`${styles.card} ${styles[`category-${node.category}`]}`}
      draggable
      onDragStart={handleDragStart}
      title={node.description ? `${node.type}\n\n${node.description}` : node.type}
    >
      <div className={styles.cardName}>{node.display_name}</div>
      <div className={styles.cardType}>{node.type}</div>
      {summary && <div className={styles.cardSummary}>{summary}</div>}
    </div>
  );
}

function groupByCategory(nodes: NodeMeta[]): Map<string, NodeMeta[]> {
  const out = new Map<string, NodeMeta[]>();
  for (const node of nodes) {
    const list = out.get(node.category) ?? [];
    list.push(node);
    out.set(node.category, list);
  }
  return out;
}
