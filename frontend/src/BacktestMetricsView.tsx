import { useEffect, useRef } from "react";
import {
  AreaSeries,
  LineSeries,
  createChart,
  type IChartApi,
  type UTCTimestamp,
} from "lightweight-charts";

import styles from "./BacktestMetricsView.module.css";

interface Metrics {
  total_return: number;
  max_drawdown: number;
  win_rate: number;
  sharpe_ratio: number;
  trade_count: number;
  avg_return: number;
  avg_hold_days: number;
}

interface EquityPoint {
  date: string;
  cumulative_return: number;
  drawdown: number;
}

function asMetrics(row: Record<string, unknown>): Metrics | null {
  const m = row.metrics;
  if (m && typeof m === "object" && "total_return" in m) {
    return m as unknown as Metrics;
  }
  return null;
}

function asEquityCurve(row: Record<string, unknown>): EquityPoint[] | null {
  const curve = row.equity_curve;
  if (Array.isArray(curve)) return curve as EquityPoint[];
  return null;
}

interface CapitalMetrics {
  initial_capital: number;
  final_capital: number;
  total_pnl: number;
  capital_return: number;
  capital_max_drawdown: number;
}

interface CapitalPoint {
  date: string;
  equity: number;
  drawdown: number;
}

// metrics dict는 initial_capital 설정 시에만 자본금 키를 가진다.
function asCapital(row: Record<string, unknown>): CapitalMetrics | null {
  const m = row.metrics;
  if (
    m &&
    typeof m === "object" &&
    typeof (m as Record<string, unknown>).initial_capital === "number"
  ) {
    return m as unknown as CapitalMetrics;
  }
  return null;
}

function asCapitalCurve(row: Record<string, unknown>): CapitalPoint[] | null {
  const c = row.capital_curve;
  if (Array.isArray(c)) return c as CapitalPoint[];
  return null;
}

function formatWon(v: number): string {
  return `${Math.round(v).toLocaleString()}원`;
}

function formatPct(v: number): string {
  return `${(v * 100).toFixed(2)}%`;
}

function formatNumber(v: number, digits = 2): string {
  return Number.isFinite(v) ? v.toFixed(digits) : "-";
}

export function hasBacktestMetrics(rows: Record<string, unknown>[]): boolean {
  return rows.length > 0 && asMetrics(rows[0]) !== null;
}

export function BacktestMetricsView({ rows }: { rows: Record<string, unknown>[] }) {
  const metrics = rows.length > 0 ? asMetrics(rows[0]) : null;
  const equityCurve = rows.length > 0 ? asEquityCurve(rows[0]) : null;
  const capital = rows.length > 0 ? asCapital(rows[0]) : null;
  const capitalCurve = rows.length > 0 ? asCapitalCurve(rows[0]) : null;
  if (!metrics) return null;

  const totalReturnClass =
    metrics.total_return >= 0 ? styles.cardValuePositive : styles.cardValueNegative;

  return (
    <div className={styles.wrap}>
      <div className={styles.cardGrid}>
        <MetricCard
          label="누적 수익률"
          value={formatPct(metrics.total_return)}
          valueClass={totalReturnClass}
        />
        <MetricCard
          label="MDD"
          value={formatPct(metrics.max_drawdown)}
          valueClass={styles.cardValueNegative}
        />
        <MetricCard label="승률" value={formatPct(metrics.win_rate)} />
        <MetricCard label="샤프" value={formatNumber(metrics.sharpe_ratio, 2)} />
        <MetricCard label="거래 수" value={metrics.trade_count.toString()} />
        <MetricCard
          label="평균 수익률"
          value={formatPct(metrics.avg_return)}
        />
        <MetricCard
          label="평균 보유일"
          value={formatNumber(metrics.avg_hold_days, 1)}
        />
      </div>
      {capital ? (
        <div className={styles.cardGrid}>
          <MetricCard
            label="초기 자본금"
            value={formatWon(capital.initial_capital)}
          />
          <MetricCard
            label="기말 자산"
            value={formatWon(capital.final_capital)}
          />
          <MetricCard
            label="총 손익"
            value={formatWon(capital.total_pnl)}
            valueClass={
              capital.total_pnl >= 0
                ? styles.cardValuePositive
                : styles.cardValueNegative
            }
          />
          <MetricCard
            label="자본 수익률"
            value={formatPct(capital.capital_return)}
            valueClass={
              capital.capital_return >= 0
                ? styles.cardValuePositive
                : styles.cardValueNegative
            }
          />
          <MetricCard
            label="자산 MDD"
            value={formatPct(capital.capital_max_drawdown)}
            valueClass={styles.cardValueNegative}
          />
        </div>
      ) : null}
      {equityCurve && equityCurve.length > 0 ? (
        <EquityCurveChart points={equityCurve} />
      ) : null}
      {capitalCurve && capitalCurve.length > 0 ? (
        <CapitalCurveChart points={capitalCurve} />
      ) : null}
    </div>
  );
}

function MetricCard({
  label,
  value,
  valueClass,
}: {
  label: string;
  value: string;
  valueClass?: string;
}) {
  return (
    <div className={styles.card}>
      <div className={styles.cardLabel}>{label}</div>
      <div className={`${styles.cardValue} ${valueClass ?? ""}`}>{value}</div>
    </div>
  );
}

function dateToTime(d: string): UTCTimestamp {
  return (new Date(d + "T00:00:00Z").getTime() / 1000) as UTCTimestamp;
}

/**
 * lightweight-charts는 time 오름차순·유니크를 강제하며 위반 시 동기 throw한다.
 * 백엔드가 날짜당 1포인트를 보장하지만, 잘못된 날짜(NaN time)나 비정렬·중복이
 * 들어와도 차트가(나아가 앱 전체가) 죽지 않도록 방어한다.
 */
function toChartSeries<T extends { date: string }>(
  points: T[],
  value: (p: T) => number,
): { time: UTCTimestamp; value: number }[] {
  const byTime = new Map<number, number>();
  for (const p of points) {
    const t = dateToTime(p.date);
    if (!Number.isFinite(t)) continue;
    byTime.set(t as number, value(p)); // 같은 time이면 마지막 값 유지
  }
  return [...byTime.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([t, v]) => ({ time: t as UTCTimestamp, value: v }));
}

function EquityCurveChart({ points }: { points: EquityPoint[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { color: "#ffffff" },
        textColor: "#1a1a1a",
      },
      grid: {
        vertLines: { color: "#f0f0f2" },
        horzLines: { color: "#f0f0f2" },
      },
      rightPriceScale: { borderColor: "#e5e5e7" },
      timeScale: { borderColor: "#e5e5e7", timeVisible: false },
    });
    chartRef.current = chart;

    const cumLine = chart.addSeries(LineSeries, {
      color: "#1976d2",
      lineWidth: 2,
      title: "누적 수익률",
      priceFormat: { type: "percent" },
    });
    cumLine.setData(toChartSeries(points, (p) => p.cumulative_return * 100));

    const ddArea = chart.addSeries(
      AreaSeries,
      {
        topColor: "rgba(211, 47, 47, 0.3)",
        bottomColor: "rgba(211, 47, 47, 0.05)",
        lineColor: "#d32f2f",
        lineWidth: 1,
        title: "Drawdown",
        priceFormat: { type: "percent" },
      },
      1,
    );
    ddArea.setData(toChartSeries(points, (p) => p.drawdown * 100));

    chart.timeScale().fitContent();

    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [points]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartTitle}>Equity Curve</div>
      <div ref={containerRef} className={styles.chart} />
    </div>
  );
}

function CapitalCurveChart({ points }: { points: CapitalPoint[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = createChart(container, {
      autoSize: true,
      layout: { background: { color: "#ffffff" }, textColor: "#1a1a1a" },
      grid: {
        vertLines: { color: "#f0f0f2" },
        horzLines: { color: "#f0f0f2" },
      },
      rightPriceScale: { borderColor: "#e5e5e7" },
      timeScale: { borderColor: "#e5e5e7", timeVisible: false },
    });
    chartRef.current = chart;

    const equityLine = chart.addSeries(LineSeries, {
      color: "#2e7d32",
      lineWidth: 2,
      title: "자산(₩)",
    });
    equityLine.setData(toChartSeries(points, (p) => p.equity));

    const ddArea = chart.addSeries(
      AreaSeries,
      {
        topColor: "rgba(211, 47, 47, 0.3)",
        bottomColor: "rgba(211, 47, 47, 0.05)",
        lineColor: "#d32f2f",
        lineWidth: 1,
        title: "Drawdown",
        priceFormat: { type: "percent" },
      },
      1,
    );
    ddArea.setData(toChartSeries(points, (p) => p.drawdown * 100));

    chart.timeScale().fitContent();
    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [points]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartTitle}>자산 곡선 (₩, 일별 평가)</div>
      <div ref={containerRef} className={styles.chart} />
    </div>
  );
}
