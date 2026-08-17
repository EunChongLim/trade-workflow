/** 이력·모니터 통합 모달의 순수 로직 (.scratch/history-monitor-merge/issues/02).
 *
 *  런 A/B 비교(.scratch/product-benchmark/issues/08)의 계산도 여기 산다 —
 *  선택 규칙·지표 3열·거래 종목 diff·자본곡선 오버레이 좌표. 렌더는 전부
 *  `RunCompareView`가 맡고 이 파일은 숫자만 만든다(테스트로 고정되는 자리).
 */

import { isLegacyMetrics, type EquityPoint } from "./backtest-metrics";
import type { TradeRow } from "./types";

/** 라이브 partialTrades(노드별 누적)를 append 순서 유지로 결합. */
export function flattenPartialTrades(
  partialTrades: Record<string, TradeRow[]>,
): { nodeId: string; row: TradeRow }[] {
  const out: { nodeId: string; row: TradeRow }[] = [];
  for (const [nodeId, rows] of Object.entries(partialTrades)) {
    for (const row of rows) {
      out.push({ nodeId, row });
    }
  }
  return out;
}

/** 과거 런 거래 테이블의 컬럼 목록을 도출한다.

 *  백테스트 거래 dict는 노드 구성에 따라 컬럼이 달라서(동적 DataFrame)
 *  첫 행들의 key 합집합을 등장 순서대로 쓰되, 객체/배열 값 컬럼(중첩 구조)은
 *  표에 못 그리므로 제외한다.
 */
export function tradeTableColumns(
  rows: Array<Record<string, unknown>>,
  sample: number = 20,
): string[] {
  const cols: string[] = [];
  const seen = new Set<string>();
  for (const row of rows.slice(0, sample)) {
    for (const [k, v] of Object.entries(row)) {
      if (seen.has(k)) continue;
      seen.add(k);
      if (v !== null && typeof v === "object") continue; // 중첩 구조 제외
      cols.push(k);
    }
  }
  return cols;
}

// ── 런 A/B 비교 (.scratch/product-benchmark/issues/08) ────────────────────

/** 비교 선택 토글 — **정확히 2개**만 유지한다.
 *
 *  3개째를 눌렀을 때 클릭을 무시하면 "왜 안 되지"로 끝나고, 이 도구의 비교는
 *  본래 두 런의 대조라 3개를 담을 자리도 없다. 그래서 **가장 오래 전에 고른
 *  것을 놓아주고** 새 선택을 받는다(FIFO) — 클릭은 항상 무언가를 한다.
 */
export function toggleCompareSelection(
  selected: string[],
  runId: string,
  max = 2,
): string[] {
  if (selected.includes(runId)) return selected.filter((id) => id !== runId);
  return [...selected, runId].slice(-max);
}

export type MetricFormat = "pct" | "points" | "ratio" | "count" | "days";

export interface MetricComparisonRow {
  key: string;
  label: string;
  /** 왜 이 숫자를 보는지 — 행 라벨 툴팁. */
  hint?: string;
  format: MetricFormat;
  a: number | null;
  b: number | null;
  /** B − A. 비교 불가이거나 한쪽 값이 없으면 null (0으로 지어내지 않는다). */
  diff: number | null;
  /** 신·구 지표를 섞어 비교하는 사고를 UI가 차단해야 하는 행. */
  incomparable: boolean;
}

interface MetricRowSpec {
  key: string;
  label: string;
  hint?: string;
  format: MetricFormat;
  /** v2에서 정의가 바뀐(또는 v2에만 있는) 지표 — v1이 섞이면 비교 불가. */
  v2Only: boolean;
}

/** 비교 표의 행 정의.
 *
 *  `v2Only`가 이 표의 안전장치다. metrics v2는 **일별 MTM 곡선**에서 나오고
 *  v1은 청산 이벤트 산술합이라, 같은 이름을 달고 있어도 다른 자로 잰 값이다
 *  (총수익률·MDD·샤프가 전부 그렇다). 반면 승률·거래수·평균보유일 같은 거래
 *  집계는 정의가 그대로라 버전이 섞여도 나란히 놓을 수 있다.
 */
const METRIC_ROWS: MetricRowSpec[] = [
  { key: "total_return", label: "총수익률", format: "pct", v2Only: true },
  {
    key: "cagr",
    label: "CAGR",
    hint: "연평균 복리 수익률 — 기간이 다른 런을 같은 자로 재는 값",
    format: "pct",
    v2Only: true,
  },
  { key: "benchmark_cagr", label: "코스피 CAGR", format: "pct", v2Only: true },
  {
    key: "excess_cagr",
    label: "초과 CAGR (코스피 대비)",
    hint: "전략 CAGR − 코스피 CAGR. 지수보다 나았는지가 이 한 줄에 있다",
    format: "points",
    v2Only: true,
  },
  { key: "max_drawdown", label: "MDD", format: "pct", v2Only: true },
  {
    key: "benchmark_max_drawdown",
    label: "코스피 MDD",
    format: "pct",
    v2Only: true,
  },
  { key: "sharpe_ratio", label: "샤프 (연율화)", format: "ratio", v2Only: true },
  { key: "sortino_ratio", label: "소르티노", format: "ratio", v2Only: true },
  { key: "calmar_ratio", label: "칼마", format: "ratio", v2Only: true },
  {
    key: "profit_factor",
    label: "Profit factor",
    hint: "총이익 ÷ |총손실| — 1 미만이면 손실이 이익보다 크다",
    format: "ratio",
    v2Only: true,
  },
  {
    key: "exposure",
    label: "노출도",
    hint: "자본이 시장에 나가 있던 시간 비율",
    format: "pct",
    v2Only: true,
  },
  { key: "win_rate", label: "승률", format: "pct", v2Only: false },
  { key: "trade_count", label: "거래 수", format: "count", v2Only: false },
  { key: "avg_return", label: "거래당 평균 수익률", format: "pct", v2Only: false },
  { key: "avg_hold_days", label: "평균 보유일", format: "days", v2Only: false },
];

type MetricsLike = Record<string, unknown> | null | undefined;

function numOf(m: MetricsLike, key: string): number | null {
  const v = m?.[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** 지표 3열(A·B·차이) 행 — v1이 섞인 행은 차이를 내지 않고 표식만 남긴다. */
export function buildMetricComparison(
  a: MetricsLike,
  b: MetricsLike,
): MetricComparisonRow[] {
  const mixedLegacy = isLegacyMetrics(a) || isLegacyMetrics(b);
  return METRIC_ROWS.map((spec) => {
    const av = numOf(a, spec.key);
    const bv = numOf(b, spec.key);
    const incomparable = spec.v2Only && mixedLegacy;
    return {
      key: spec.key,
      label: spec.label,
      ...(spec.hint ? { hint: spec.hint } : {}),
      format: spec.format,
      a: av,
      b: bv,
      diff: incomparable || av === null || bv === null ? null : bv - av,
      incomparable,
    };
  });
}

export interface TickerDiffRow {
  ticker: string;
  name: string | null;
  side: "a-only" | "b-only" | "both";
  aCount: number;
  bCount: number;
  /** 그 런에서의 평균 return_pct. 거래가 없으면 null. */
  aReturn: number | null;
  bReturn: number | null;
}

interface TickerAgg {
  name: string | null;
  count: number;
  sum: number;
}

function aggregateByTicker(
  trades: Array<Record<string, unknown>>,
): Map<string, TickerAgg> {
  const out = new Map<string, TickerAgg>();
  for (const t of trades) {
    const ticker = typeof t.ticker === "string" ? t.ticker : null;
    if (!ticker) continue;
    const cur = out.get(ticker) ?? { name: null, count: 0, sum: 0 };
    if (cur.name === null && typeof t.name === "string") cur.name = t.name;
    const r = t.return_pct;
    cur.count += 1;
    if (typeof r === "number" && Number.isFinite(r)) cur.sum += r;
    out.set(ticker, cur);
  }
  return out;
}

const SIDE_ORDER = { "a-only": 0, "b-only": 1, both: 2 } as const;

/** 거래 종목 diff — "A만 / B만 / 공통"과 각 런에서의 수익률.
 *
 *  두 런이 같은 종목을 잡았는데 성과가 갈렸는지, 아예 다른 종목을 잡았는지는
 *  지표 표만으로는 안 보인다. 여러 번 거래한 종목은 평균으로 접는다.
 */
export function diffTradeTickers(
  aTrades: Array<Record<string, unknown>>,
  bTrades: Array<Record<string, unknown>>,
): TickerDiffRow[] {
  const aAgg = aggregateByTicker(aTrades);
  const bAgg = aggregateByTicker(bTrades);
  const tickers = [...new Set([...aAgg.keys(), ...bAgg.keys()])];
  const rows: TickerDiffRow[] = tickers.map((ticker) => {
    const ag = aAgg.get(ticker);
    const bg = bAgg.get(ticker);
    return {
      ticker,
      name: ag?.name ?? bg?.name ?? null,
      side: ag && bg ? "both" : ag ? "a-only" : "b-only",
      aCount: ag?.count ?? 0,
      bCount: bg?.count ?? 0,
      aReturn: ag && ag.count > 0 ? ag.sum / ag.count : null,
      bReturn: bg && bg.count > 0 ? bg.sum / bg.count : null,
    };
  });
  return rows.sort(
    (x, y) =>
      SIDE_ORDER[x.side] - SIDE_ORDER[y.side] || x.ticker.localeCompare(y.ticker),
  );
}

/** 오버레이 좌표 — x는 공통 날짜 축의 0~1 위치, y는 누적수익률(분수). */
export interface OverlayPoint {
  x: number;
  y: number;
}

export interface EquityOverlay {
  a: OverlayPoint[];
  b: OverlayPoint[];
  /** 벤치마크(코스피) 선. 어느 런에도 없으면 빈 배열. */
  benchmark: OverlayPoint[];
  /** 그 회색 선이 **누구의 기간**에서 온 것인지 — 범례가 거짓말하지 않게. */
  benchmarkFrom: "A" | "B" | null;
  minY: number;
  maxY: number;
  startDate: string;
  endDate: string;
  /** 신·구 혼재라 **그리지 않은** 쪽. null이면 둘 다 같은 자로 잰 곡선. */
  excluded: "A" | "B" | null;
}

/** 각 런이 구버전(metrics v1) 기록인지 — 호출부가 `isLegacyMetrics`로 판정해 넘긴다. */
export interface EquityOverlayOptions {
  aLegacy?: boolean;
  bLegacy?: boolean;
}

function pointTime(p: EquityPoint): number {
  return Date.parse(p.date);
}

function cumulativeOf(p: EquityPoint, first: EquityPoint): number {
  if (typeof p.cumulative_return === "number") return p.cumulative_return;
  // 옛 곡선은 cumulative_return이 없을 수 있다 — 첫 값 기준 정규화로 대체.
  return first.equity > 0 ? p.equity / first.equity - 1 : 0;
}

function benchmarkSeries(curve: EquityPoint[]): EquityPoint[] {
  return curve.filter((p) => typeof p.benchmark_equity === "number");
}

/** 두 런의 자본곡선 + 벤치마크를 한 좌표계에 올린다.
 *
 *  기간이 다른 두 런도 **날짜 축을 공유**해야 "언제 갈라졌나"를 볼 수 있다.
 *  둘 다 곡선이 없으면 null — 빈 차트 틀을 그려 데이터가 있는 척하지 않는다.
 *
 *  **신·구 혼재(v1 하나 + v2 하나)는 겹쳐 그리지 않는다.** v1 런에도 같은
 *  스키마의 `equity_curve`가 있어서(이벤트축 실현 곡선 — 청산 거래마다 1점)
 *  그냥 겹쳐지지만, 일별 복리 MTM 곡선과는 **다른 자로 잰 그림**이다. 지표
 *  표가 뺄셈을 거부하는 바로 그 두 런을 차트가 나란히 겹쳐 놓으면, 눈이
 *  먼저 비교해 버려 정직하게 만든 지표를 그림으로 되돌리게 된다. 회색·점선
 *  으로 눌러도 곡선의 **모양**은 그대로 비교되므로, 아예 빼고 그 사실을
 *  `excluded`로 알린다(둘 다 v1이면 같은 자라 그대로 겹쳐 그린다).
 */
export function buildEquityOverlay(
  aCurve: EquityPoint[],
  bCurve: EquityPoint[],
  options: EquityOverlayOptions = {},
): EquityOverlay | null {
  const aLegacy = options.aLegacy === true;
  const bLegacy = options.bLegacy === true;
  const excluded: "A" | "B" | null =
    aLegacy === bLegacy ? null : aLegacy ? "A" : "B";
  if (excluded === "A") aCurve = [];
  if (excluded === "B") bCurve = [];

  const all = [...aCurve, ...bCurve].filter((p) => !Number.isNaN(pointTime(p)));
  if (all.length === 0) return null;
  const times = all.map(pointTime);
  const tMin = Math.min(...times);
  const tMax = Math.max(...times);
  const span = tMax - tMin;
  const xOf = (p: EquityPoint) => (span > 0 ? (pointTime(p) - tMin) / span : 0);

  const project = (curve: EquityPoint[]): OverlayPoint[] => {
    if (curve.length === 0) return [];
    const first = curve[0];
    return curve.map((p) => ({ x: xOf(p), y: cumulativeOf(p, first) }));
  };

  const benchOwn = benchmarkSeries(aCurve);
  const benchOther = benchmarkSeries(bCurve);
  const benchSource = benchOwn.length > 0 ? benchOwn : benchOther;
  const benchBase = benchSource[0]?.benchmark_equity ?? 0;
  const benchmark: OverlayPoint[] =
    benchBase > 0
      ? benchSource.map((p) => ({
          x: xOf(p),
          y: (p.benchmark_equity as number) / benchBase - 1,
        }))
      : [];

  const a = project(aCurve);
  const b = project(bCurve);
  const ys = [...a, ...b, ...benchmark].map((p) => p.y);
  const sorted = [...all].sort((p, q) => pointTime(p) - pointTime(q));
  return {
    a,
    b,
    benchmark,
    benchmarkFrom:
      benchmark.length === 0 ? null : benchOwn.length > 0 ? "A" : "B",
    minY: Math.min(...ys),
    maxY: Math.max(...ys),
    startDate: sorted[0].date,
    endDate: sorted[sorted.length - 1].date,
    excluded,
  };
}
