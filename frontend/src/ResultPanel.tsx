import { BacktestMetricsView, hasBacktestMetrics } from "./BacktestMetricsView";
import { CandleChartView } from "./CandleChartView";
import { StockDetailCardView } from "./StockDetailCardView";
import styles from "./ResultPanel.module.css";
import type { PipelineResult } from "./types";

const HIDDEN_TABLE_COLUMNS = new Set([
  "metrics",
  "equity_curve",
  "ohlcv",
  "card",
]);

function hasOhlcvSeries(rows: Record<string, unknown>[]): boolean {
  return rows.length > 0 && Array.isArray(rows[0].ohlcv);
}

function hasStockDetailCard(rows: Record<string, unknown>[]): boolean {
  return (
    rows.length > 0 &&
    rows[0].card !== null &&
    typeof rows[0].card === "object" &&
    !Array.isArray(rows[0].card)
  );
}

export interface ResultPanelProps {
  result: PipelineResult | null;
  error: string | null;
  running: boolean;
  /** 선택된 노드 — 있으면 그 시점 DataFrame을 미리보기. 없으면 terminal 결과. */
  selectedNodeId: string | null;
}

export function ResultPanel({
  result,
  error,
  running,
  selectedNodeId,
}: ResultPanelProps) {
  if (running) {
    return <p className={styles.message}>실행 중...</p>;
  }
  if (error) {
    return <p className={`${styles.message} ${styles.error}`}>{error}</p>;
  }
  if (!result) {
    return <p className={styles.message}>실행 결과 없음</p>;
  }

  // 노드 선택 시 → 그 시점 DataFrame 미리보기 (CONTEXT.md의 노드 결과 관찰 모델)
  if (selectedNodeId !== null) {
    const rows = result.node_results[selectedNodeId];
    if (rows === undefined) {
      return (
        <p className={styles.message}>
          선택 노드의 결과가 없습니다 (아직 실행되지 않았거나 노드가 ID 변경됨)
        </p>
      );
    }
    return (
      <section className={styles.section}>
        <header className={styles.sectionHeader}>
          <span className={styles.nodeId}>{selectedNodeId}</span>
          <span className={styles.rowCount}>{rows.length}건 · 선택 노드 미리보기</span>
        </header>
        <ResultBody rows={rows} />
      </section>
    );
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
            <ResultBody rows={rows} />
          </section>
        );
      })}
    </div>
  );
}

function ResultBody({ rows }: { rows: Record<string, unknown>[] }) {
  // ohlcv > card > metrics > 일반 표 우선순위 — Output 노드 의도가 명확하므로 전용 뷰 우선.
  if (hasOhlcvSeries(rows)) return <CandleChartView rows={rows} />;
  if (hasStockDetailCard(rows)) return <StockDetailCardView rows={rows} />;
  if (hasBacktestMetrics(rows)) {
    return (
      <>
        <BacktestMetricsView rows={rows} />
        <ResultTable rows={rows} />
      </>
    );
  }
  return <ResultTable rows={rows} />;
}

function ResultTable({ rows }: { rows: Record<string, unknown>[] }) {
  if (rows.length === 0) {
    return <p className={styles.message}>(빈 결과)</p>;
  }
  const columns = Object.keys(rows[0]).filter(
    (c) => !HIDDEN_TABLE_COLUMNS.has(c),
  );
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
