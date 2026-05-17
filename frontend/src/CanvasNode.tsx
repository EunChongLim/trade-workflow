import { Handle, Position, type NodeProps } from "@xyflow/react";

import styles from "./CanvasNode.module.css";
import type { NodeCategory, NodeRunStatus } from "./types";

export interface CanvasNodeData extends Record<string, unknown> {
  label: string; // display_name
  type: string; // backend type_name
  category: NodeCategory;
  params: Record<string, unknown>;
  status?: NodeRunStatus;
}

export function CanvasNode({ data, selected }: NodeProps) {
  const d = data as CanvasNodeData;
  const showTarget = d.category !== "source";
  const showSource = d.category !== "output" && d.category !== "meta";
  const status = d.status;

  const statusClass = status ? styles[`status-${status}`] : "";

  return (
    <div
      className={`${styles.node} ${styles[`category-${d.category}`]} ${statusClass} ${selected ? styles.selected : ""}`}
    >
      {showTarget && (
        <Handle type="target" position={Position.Left} className={styles.handle} />
      )}
      <div className={styles.label}>{d.label}</div>
      <div className={styles.type}>{d.type}</div>
      {showSource && (
        <Handle type="source" position={Position.Right} className={styles.handle} />
      )}
      {status && status !== "pending" && (
        <span className={`${styles.statusBadge} ${styles[`status-${status}`]}`}>
          <StatusGlyph status={status} />
        </span>
      )}
    </div>
  );
}

function StatusGlyph({ status }: { status: NodeRunStatus }) {
  switch (status) {
    case "running":
      return <span className={styles.spinner} />;
    case "done":
      return <span>✓</span>;
    case "error":
      return <span>✗</span>;
    case "cancelled":
      return <span>—</span>;
    case "skipped":
      return <span title="백테스트 전용 입력 — top-level 실행 생략">⤼</span>;
    default:
      return null;
  }
}
