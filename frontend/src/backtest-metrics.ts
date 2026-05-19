export interface Metrics {
  total_return: number;
  max_drawdown: number;
  win_rate: number;
  sharpe_ratio: number;
  trade_count: number;
  avg_return: number;
  avg_hold_days: number;
}

export function asMetrics(row: Record<string, unknown>): Metrics | null {
  const m = row.metrics;
  if (m && typeof m === "object" && "total_return" in m) {
    return m as unknown as Metrics;
  }
  return null;
}

export function hasBacktestMetrics(rows: Record<string, unknown>[]): boolean {
  return rows.length > 0 && asMetrics(rows[0]) !== null;
}
