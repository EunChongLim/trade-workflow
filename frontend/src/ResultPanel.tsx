import styles from "./ResultPanel.module.css";
import type { PipelineResult } from "./types";

export interface ResultPanelProps {
  result: PipelineResult | null;
  error: string | null;
  running: boolean;
}

export function ResultPanel({ result, error, running }: ResultPanelProps) {
  if (running) {
    return <p className={styles.message}>실행 중...</p>;
  }
  if (error) {
    return <p className={`${styles.message} ${styles.error}`}>{error}</p>;
  }
  if (!result) {
    return <p className={styles.message}>실행 결과 없음</p>;
  }

  if (result.terminal_node_ids.length === 0) {
    return <p className={styles.message}>terminal 노드가 없습니다</p>;
  }

  return (
    <div>
      {result.terminal_node_ids.map((nodeId) => {
        const rows = result.node_results[nodeId] ?? [];
        return (
          <section key={nodeId} className={styles.section}>
            <header className={styles.sectionHeader}>
              <span className={styles.nodeId}>{nodeId}</span>
              <span className={styles.rowCount}>{rows.length}건</span>
            </header>
            <ResultTable rows={rows} />
          </section>
        );
      })}
    </div>
  );
}

function ResultTable({ rows }: { rows: Record<string, unknown>[] }) {
  if (rows.length === 0) {
    return <p className={styles.message}>(빈 결과)</p>;
  }
  const columns = Object.keys(rows[0]);
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c}>{formatCell(row[c])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") {
    return Number.isInteger(value) ? value.toString() : value.toFixed(4);
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  return String(value);
}
