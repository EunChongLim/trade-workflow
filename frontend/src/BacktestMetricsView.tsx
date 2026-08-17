/** 백테스트 지표 뷰 — 수익 / 위험·품질 2그룹 카드 + 자산곡선(벤치마크 병기).
 *
 *  카드 그리드는 섹션 + 카드 컴포넌트 구조라 이후 이슈가 카드만 꽂으면 된다.
 *  각 카드의 title 툴팁이 그 숫자의 정의 한 줄을 들고 있다 — 이름이 거짓말하지
 *  않게 하는 게 이 뷰의 계약 (.scratch/product-benchmark/issues/01 E).
 */

import { useEffect, useRef, type ReactNode } from "react";
import {
  AreaSeries,
  LineSeries,
  createChart,
  type IChartApi,
  type UTCTimestamp,
} from "lightweight-charts";

import styles from "./BacktestMetricsView.module.css";
import {
  asEquityCurve,
  asMetrics,
  formatNumber,
  formatPct,
  formatPoints,
  formatWon,
  hasBenchmark,
  isLegacyMetrics,
  type EquityPoint,
} from "./backtest-metrics";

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

function signClass(v: number | null | undefined): string | undefined {
  if (typeof v !== "number" || !Number.isFinite(v)) return undefined;
  return v >= 0 ? styles.cardValuePositive : styles.cardValueNegative;
}

export function BacktestMetricsView({ rows }: { rows: Record<string, unknown>[] }) {
  const metrics = rows.length > 0 ? asMetrics(rows[0]) : null;
  const equityCurve = rows.length > 0 ? asEquityCurve(rows[0]) : [];
  const capital = rows.length > 0 ? asCapital(rows[0]) : null;
  const capitalCurve = rows.length > 0 ? asCapitalCurve(rows[0]) : null;
  if (!metrics) return null;

  const legacy = isLegacyMetrics(metrics);
  const benchmark = hasBenchmark(metrics);

  return (
    <div className={styles.wrap}>
      {legacy && (
        <p className={styles.legacyNotice}>
          ⚠️ 구버전 지표 — 재실행 필요. 이 런의 수익률·MDD·샤프는 청산일에만
          점을 찍는 옛 정의(산술합·실현 기준·기간 미정규화)로 계산됐습니다.
          새 지표(일별 평가 기준)와 섞어 비교하지 마세요. 아래 “—”는 이 런에
          없는 신규 지표입니다.
        </p>
      )}

      <MetricSection title="수익">
        <MetricCard
          label="누적 수익률"
          value={formatPct(metrics.total_return)}
          valueClass={signClass(metrics.total_return)}
          hint={
            legacy
              ? "구버전 — 거래별 수익률을 슬롯 수로 나눠 산술 합산한 값"
              : "기간 총수익 — 자산곡선 끝/시작 − 1 (일별 평가 기준)"
          }
        />
        <MetricCard
          label="CAGR"
          value={formatPct(metrics.cagr)}
          valueClass={signClass(metrics.cagr)}
          hint="연평균 성장률 — 연 252영업일 가정으로 연율화"
        />
        <MetricCard
          label="코스피 대비"
          value={formatPoints(metrics.excess_cagr)}
          valueClass={signClass(metrics.excess_cagr)}
          hint="초과 CAGR — 전략 CAGR − 벤치마크 CAGR (%포인트)"
        />
        <MetricCard
          label="코스피 수익률"
          value={formatPct(metrics.benchmark_return)}
          valueClass={signClass(metrics.benchmark_return)}
          hint="같은 기간 지수 buy&hold 수익률 (지수 조회 실패 시 —)"
        />
      </MetricSection>

      <MetricSection title="위험 · 품질">
        <MetricCard
          label="MDD"
          value={formatPct(metrics.max_drawdown)}
          valueClass={styles.cardValueNegative}
          hint={
            legacy
              ? "구버전 — 실현 손익만 반영(보유 중 평가손실 미포함)"
              : "최대 낙폭 — 일별 평가 기준, 보유 중 미실현 손실 포함"
          }
        />
        <MetricCard
          label="샤프"
          value={formatNumber(metrics.sharpe_ratio)}
          hint={
            legacy
              ? "구버전 — 거래별 평균/표준편차(기간 정규화·연율화 없음)"
              : "연율화 샤프 — 일별 수익률 기준, 무위험수익률 0 가정"
          }
        />
        <MetricCard
          label="소르티노"
          value={formatNumber(metrics.sortino_ratio)}
          hint="연율화 소르티노 — 하락일 수익률의 산포만으로 나눈 값"
        />
        <MetricCard
          label="칼마"
          value={formatNumber(metrics.calmar_ratio)}
          hint="칼마 — CAGR ÷ |MDD|. 낙폭 한 단위당 수익"
        />
        <MetricCard
          label="손익비(PF)"
          value={formatNumber(metrics.profit_factor)}
          hint="Profit Factor — 이익 거래 순손익 합 ÷ |손실 거래 순손익 합|"
        />
        <MetricCard
          label="승률"
          value={formatPct(metrics.win_rate, 1)}
          hint="순수익(수수료·세금 차감) > 0인 거래 비율"
        />
        <MetricCard
          label="가동률"
          value={formatPct(metrics.exposure, 1)}
          hint="exposure — 일별 (보유 종목 수 ÷ 최대 보유 수)의 평균"
        />
        <MetricCard
          label="거래 수"
          value={metrics.trade_count?.toString() ?? "—"}
          hint="청산까지 완료된 거래 건수"
        />
        <MetricCard
          label="평균 보유일"
          value={formatNumber(metrics.avg_hold_days, 1)}
          hint="진입~청산 영업일 평균"
        />
      </MetricSection>

      {capital ? (
        <MetricSection title="자본금 (₩)">
          <MetricCard
            label="초기 자본금"
            value={formatWon(capital.initial_capital)}
            hint="설정한 시작 현금"
          />
          <MetricCard
            label="기말 자산"
            value={formatWon(capital.final_capital)}
            hint="마지막 청산 후 현금 잔고"
          />
          <MetricCard
            label="총 손익"
            value={formatWon(capital.total_pnl)}
            valueClass={signClass(capital.total_pnl)}
            hint="기말 자산 − 초기 자본금"
          />
          <MetricCard
            label="자본 수익률"
            value={formatPct(capital.capital_return)}
            valueClass={signClass(capital.capital_return)}
            hint="현금계좌 기준 수익률 (사이징·현금제약 반영)"
          />
          <MetricCard
            label="자산 MDD"
            value={formatPct(capital.capital_max_drawdown)}
            valueClass={styles.cardValueNegative}
            hint="현금계좌 일별 평가 기준 최대 낙폭"
          />
        </MetricSection>
      ) : null}

      {equityCurve.length > 0 ? (
        <EquityCurveChart points={equityCurve} showBenchmark={benchmark} />
      ) : null}
      {capitalCurve && capitalCurve.length > 0 ? (
        <CapitalCurveChart points={capitalCurve} />
      ) : null}
    </div>
  );
}

function MetricSection({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className={styles.section}>
      <div className={styles.sectionTitle}>{title}</div>
      <div className={styles.cardGrid}>{children}</div>
    </section>
  );
}

function MetricCard({
  label,
  value,
  valueClass,
  hint,
}: {
  label: string;
  value: string;
  valueClass?: string;
  hint?: string;
}) {
  return (
    <div className={styles.card} title={hint}>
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
    const v = value(p);
    if (!Number.isFinite(v)) continue;
    byTime.set(t as number, v); // 같은 time이면 마지막 값 유지
  }
  return [...byTime.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([t, v]) => ({ time: t as UTCTimestamp, value: v }));
}

/** 벤치마크를 전략과 같은 자(누적 수익률 %)로 환산 — equity[0] 기준 정규화값. */
function benchmarkCumulative(points: EquityPoint[]): (p: EquityPoint) => number {
  const base = points[0]?.benchmark_equity;
  return (p) =>
    typeof base === "number" && base > 0 && typeof p.benchmark_equity === "number"
      ? (p.benchmark_equity / base - 1) * 100
      : Number.NaN;
}

function EquityCurveChart({
  points,
  showBenchmark,
}: {
  points: EquityPoint[];
  showBenchmark: boolean;
}) {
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
      title: "전략",
      priceFormat: { type: "percent" },
    });
    cumLine.setData(toChartSeries(points, (p) => p.cumulative_return * 100));

    if (showBenchmark) {
      const benchLine = chart.addSeries(LineSeries, {
        color: "#9e9e9e",
        lineWidth: 1,
        title: "코스피",
        priceFormat: { type: "percent" },
      });
      benchLine.setData(toChartSeries(points, benchmarkCumulative(points)));
    }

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
  }, [points, showBenchmark]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartTitle}>자산 곡선 (일별 평가, 누적 %)</div>
      <div className={styles.legend}>
        <span className={styles.legendItem}>
          <span
            className={styles.legendSwatch}
            style={{ background: "#1976d2" }}
          />
          전략
        </span>
        {showBenchmark && (
          <span className={styles.legendItem}>
            <span
              className={styles.legendSwatch}
              style={{ background: "#9e9e9e" }}
            />
            코스피 (buy&hold)
          </span>
        )}
        <span className={styles.legendItem}>
          <span
            className={styles.legendSwatch}
            style={{ background: "#d32f2f" }}
          />
          Drawdown
        </span>
      </div>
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
