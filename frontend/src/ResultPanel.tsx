import { BacktestMetricsView } from "./BacktestMetricsView";
import { hasBacktestMetrics } from "./backtest-metrics";
import { CandleChartView } from "./CandleChartView";
import { StockDetailCardView } from "./StockDetailCardView";
import {
  buildResultFilename,
  serializeResultJson,
  triggerJsonDownload,
} from "./download-result";
import styles from "./ResultPanel.module.css";
import type { PipelineResult } from "./types";

const HIDDEN_TABLE_COLUMNS = new Set([
  "metrics",
  "equity_curve",
  "capital_curve",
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
  running: boolean;
  /** 선택된 노드 — 있으면 그 시점 DataFrame을 미리보기. 없으면 terminal 결과. */
  selectedNodeId: string | null;
  /** 선택 노드가 메타-전용 상류라 top-level 실행이 생략됨 (ADR 0001). */
  selectedNodeSkipped?: boolean;
  /** 현재 로드된 워크스페이스 이름 — 다운로드 파일이름 슬러그.
   *  null이면 generic 'pipeline-result'. (.scratch/result-download/issues/01) */
  workspaceName?: string | null;
}

export function ResultPanel({
  result,
  running,
  selectedNodeId,
  selectedNodeSkipped = false,
  workspaceName = null,
}: ResultPanelProps) {
  // 진행률은 App의 별도 영역이 소유. 여기서는 실행 중에도 완료 노드 결과를
  // 보여준다 (finished 이벤트가 node_results를 부분 누적).
  if (!result) {
    return (
      <p className={styles.message}>
        아직 실행 결과가 없습니다. 노드를 연결하고 상단의 “실행”을 누르세요.
        각 노드를 클릭하면 그 시점의 중간 결과를 미리 볼 수 있습니다.
      </p>
    );
  }

  const onDownload = () => {
    triggerJsonDownload(
      buildResultFilename(workspaceName),
      serializeResultJson(result),
    );
  };

  let body: React.ReactElement;
  if (selectedNodeId !== null) {
    const rows = result.node_results[selectedNodeId];
    if (rows === undefined) {
      if (selectedNodeSkipped) {
        body = (
          <p className={styles.message}>
            이 노드는 백테스트 전용 입력입니다 — 백테스트 노드가 시점마다
            다시 실행하므로 단독 미리보기는 생략됩니다. 결과는 백테스트
            노드를 클릭해 확인하세요. (ADR 0001)
          </p>
        );
      } else {
        body = (
          <p className={styles.message}>
            {running
              ? "이 노드는 아직 실행 전/중입니다 — 완료되면 결과가 여기에 표시됩니다."
              : "이 노드의 결과가 없습니다. 마지막 실행 이후 추가/변경된 노드일 수 있습니다 — 다시 “실행”하면 채워집니다."}
          </p>
        );
      }
    } else {
      body = (
        <section className={styles.section}>
          <header className={styles.sectionHeader}>
            <span className={styles.nodeId}>{selectedNodeId}</span>
            <span className={styles.rowCount}>{rows.length}건 · 선택 노드 미리보기</span>
          </header>
          <ResultBody rows={rows} />
        </section>
      );
    }
  } else if (result.terminal_node_ids.length === 0) {
    body = (
      <p className={styles.message}>
        {running
          ? "실행 중 — 완료된 노드를 클릭하면 그 노드의 중간 결과를 미리 볼 수 있습니다."
          : "terminal 노드가 없습니다"}
      </p>
    );
  } else {
    body = (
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

  return (
    <div>
      <header className={styles.panelHeader}>
        <button
          type="button"
          className={styles.downloadButton}
          onClick={onDownload}
          title="현재 결과 전체를 JSON 파일로 다운로드 (Claude 분석용)"
        >
          📥 JSON 다운로드
        </button>
      </header>
      {body}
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
    return (
      <p className={styles.message}>
        통과한 종목이 없습니다. 앞단 Filter 조건이 너무 엄격하거나, 기준일에
        데이터가 부족할 수 있습니다. 각 노드를 클릭해 어느 단계에서 0건이
        되는지 확인해 보세요.
      </p>
    );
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
