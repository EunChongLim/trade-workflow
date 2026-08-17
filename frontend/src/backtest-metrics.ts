/** 백테스트 지표 타입·포맷터 (.scratch/product-benchmark/issues/01).
 *
 *  metrics v2 = 일별 MTM 자산곡선 기반(시간축·미실현 포함). v1(= metrics_version
 *  없음)은 이벤트축 산술합·실현 기준 MDD라 신·구를 섞어 비교하면 안 된다 —
 *  `isLegacyMetrics`가 그 판별점이고 UI가 이걸로 차단한다.
 */

export interface Metrics {
  // ── 수익 (일별 수익률 기반, 연 252영업일 가정) ──
  total_return: number;
  cagr?: number;
  // ── 위험·품질 ──
  max_drawdown: number;
  sharpe_ratio: number;
  sortino_ratio?: number | null;
  calmar_ratio?: number | null;
  profit_factor?: number | null;
  exposure?: number;
  // 곡선 진실원본 — capital=현금계좌 MTM, slot=슬롯 균등분할 MTM
  equity_basis?: "capital" | "slot";
  /** 자산이 0 이하로 소진된 구간이 있음 — 비율 지표(CAGR·샤프)가 미정의/표본 절단. */
  equity_depleted?: boolean;
  metrics_version?: number;
  // ── 거래 집계 ──
  win_rate: number;
  trade_count: number;
  avg_return: number;
  avg_hold_days: number;
  // ── 레거시(개명 보존) — 옛 headline 숫자 ──
  slot_return_approx?: number;
  realized_max_drawdown?: number;
  trade_edge_ratio?: number;
  // ── 벤치마크 (지수 조회 실패 시 키 자체가 없음) ──
  benchmark_return?: number;
  benchmark_cagr?: number;
  benchmark_max_drawdown?: number;
  excess_cagr?: number;
  beta?: number | null;
  alpha?: number | null;
}

/** 자산곡선 포인트 — capital/slot 어느 basis든 같은 스키마. */
export interface EquityPoint {
  date: string;
  equity: number;
  cumulative_return: number;
  drawdown: number;
  /** 지수 buy&hold를 equity[0] 기준 정규화한 값. 벤치마크 없으면 부재. */
  benchmark_equity?: number;
}

export function asMetrics(row: Record<string, unknown>): Metrics | null {
  const m = row.metrics;
  if (m && typeof m === "object" && "total_return" in m) {
    return m as unknown as Metrics;
  }
  return null;
}

export function asEquityCurve(row: Record<string, unknown>): EquityPoint[] {
  const curve = row.equity_curve;
  return Array.isArray(curve) ? (curve as EquityPoint[]) : [];
}

export function hasBacktestMetrics(rows: Record<string, unknown>[]): boolean {
  return rows.length > 0 && asMetrics(rows[0]) !== null;
}

/** Metrics 전량이든 목록 요약(nullable 부분집합)이든 받는 느슨한 형태. */
type MetricsLike = Partial<Record<keyof Metrics, unknown>>;

/** v1(구버전 지표) 런인가 — *지표가 있는데* 버전이 없을 때만.
 *
 *  거래 0건 런·Trade 노드 없는 발굴 전용 런은 metrics 자체가 없다(백엔드가
 *  빈 결과에 metrics 컬럼을 붙이지 않음). 그건 "구버전"이 아니라 "지표 없음"
 *  이고, 오늘 돌린 런에 "재실행 필요" 배지를 달면 배지가 늑대소년이 된다.
 */
export function isLegacyMetrics(m: MetricsLike | null | undefined): boolean {
  return (
    typeof m?.total_return === "number" &&
    typeof m?.metrics_version !== "number"
  );
}

/** 벤치마크가 붙은 런인가 (지수 조회 실패 런은 카드/라인을 숨긴다). */
export function hasBenchmark(m: MetricsLike | null | undefined): boolean {
  return typeof m?.benchmark_return === "number";
}

type Num = number | null | undefined;

function isNum(v: Num): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function formatPct(v: Num, digits = 2): string {
  return isNum(v) ? `${(v * 100).toFixed(digits)}%` : "—";
}

export function formatNumber(v: Num, digits = 2): string {
  return isNum(v) ? v.toFixed(digits) : "—";
}

export function formatWon(v: Num): string {
  return isNum(v) ? `${Math.round(v).toLocaleString()}원` : "—";
}

/** 벤치마크 대비 초과분 — 비율 차이라 %가 아니라 %p, 부호를 항상 붙인다. */
export function formatPoints(v: Num, digits = 1): string {
  if (!isNum(v)) return "—";
  const pts = v * 100;
  return `${pts >= 0 ? "+" : ""}${pts.toFixed(digits)}%p`;
}
