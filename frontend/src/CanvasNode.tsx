import { Handle, Position, type NodeProps } from "@xyflow/react";

import styles from "./CanvasNode.module.css";
import type { NodeCategory } from "./types";

export interface CanvasNodeData extends Record<string, unknown> {
  label: string; // display_name
  type: string; // backend type_name
  category: NodeCategory;
  params: Record<string, unknown>;
}

export function CanvasNode({ data, selected }: NodeProps) {
  const d = data as CanvasNodeData;
  const showTarget = d.category !== "source";
  const showSource = d.category !== "output";

  return (
    <div
      className={`${styles.node} ${styles[`category-${d.category}`]} ${selected ? styles.selected : ""}`}
    >
      {showTarget && (
        <Handle type="target" position={Position.Left} className={styles.handle} />
      )}
      <div className={styles.label}>{d.label}</div>
      <div className={styles.type}>{d.type}</div>
      {showSource && (
        <Handle type="source" position={Position.Right} className={styles.handle} />
      )}
    </div>
  );
}
