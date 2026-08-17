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
  /** 이 런이 깔고 있는 비용·체결 가정 (이슈 03). 없는 기록 = 고지 불가. */
  assumptions?: Assumptions;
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

/** 백테스트가 깔고 있는 비용·체결 가정 — 백엔드 `metrics.assumptions` 그대로. */
export interface Assumptions {
  /** 위탁수수료율(분수). 매수·매도 양방향. */
  commission_pct: number;
  /** 증권거래세율(분수). 매도 시에만. */
  tax_pct: number;
  /** 슬리피지율(분수). 편도 — 매수 ×(1+s)·매도 ×(1−s). */
  slippage_pct: number;
  /** 체결 규칙 코드 (next_day_open / next_day_close / limit_price). */
  entry_rule: string;
  entry_limit_pct?: number | null;
  take_profit_pct?: number | null;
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

/** 가정 고지 배너의 값 출처 — 결과 데이터에 없으면 null(지어내지 않는다).
 *
 *  구버전 기록엔 `assumptions`가 아예 없다. 그럴 때 기본값(0.015%/0.20%/0)을
 *  가정해 배너를 그리면, 다른 비용으로 돌린 런에 대해 배너가 조용히 거짓말을
 *  한다 — 고지가 오히려 오도가 되므로 배너 자체를 접는다.
 */
export function asAssumptions(
  m: MetricsLike | null | undefined,
): Assumptions | null {
  const a = m?.assumptions;
  if (!a || typeof a !== "object") return null;
  const r = a as Record<string, unknown>;
  const required = ["commission_pct", "tax_pct", "slippage_pct"] as const;
  if (required.some((k) => typeof r[k] !== "number")) return null;
  if (typeof r.entry_rule !== "string") return null;
  return a as Assumptions;
}

/** 왕복 거래비용 = 수수료 ×2(매수·매도) + 세금 ×1(매도) + 슬리피지 ×2(편도 왕복). */
export function roundTripCostPct(a: Assumptions): number {
  return 2 * a.commission_pct + a.tax_pct + 2 * a.slippage_pct;
}

/** 익절 목표 한 건 중 비용이 먹는 비율. 목표가 없거나 0이면 정의 불가(null). */
export function costShareOfTakeProfit(a: Assumptions): number | null {
  const tp = a.take_profit_pct;
  if (typeof tp !== "number" || !Number.isFinite(tp) || tp <= 0) return null;
  return roundTripCostPct(a) / tp;
}

const ENTRY_RULE_LABELS: Record<string, string> = {
  next_day_open: "익일 시가 체결",
  next_day_close: "익일 종가 체결",
};

/** 체결 규칙을 사람 말로. 모르는 코드는 원문 그대로 — 사람 말인 척하지 않는다. */
export function formatEntryRule(a: Assumptions): string {
  if (a.entry_rule === "limit_price") {
    return `익일 지정가 체결 (시가 대비 ${formatPct(a.entry_limit_pct)})`;
  }
  return ENTRY_RULE_LABELS[a.entry_rule] ?? a.entry_rule;
}

/** 지표가 어느 자로 잰 것인지 — 이슈 01의 equity_basis를 사람 말로. */
export function formatBasisAssumption(
  basis: "capital" | "slot" | undefined,
): string | null {
  if (basis === "capital") {
    return "현금계좌 MTM 기준 — 주 단위 반올림·현금 제약·계좌 차단기가 반영된 실제 계좌 평가입니다.";
  }
  if (basis === "slot") {
    return "슬롯 균등분할 가정 — 실제 주 단위 반올림·현금제약 미반영. 손익이 다음 베팅에 재투자되지 않습니다(비복리).";
  }
  return null;
}

type Num = number | null | undefined;

function isNum(v: Num): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function formatPct(v: Num, digits = 2): string {
  return isNum(v) ? `${(v * 100).toFixed(digits)}%` : "—";
}

/** 요율 표기 — 자릿수가 제각각인 수수료·세금·슬리피지를 군더더기 0 없이.
 *
 *  0.00015 → "0.015%", 0.002 → "0.2%", 0 → "0%". 고정 소수점으로 찍으면
 *  같은 줄에서 "0.015% · 0.200% · 0.000%"처럼 읽는 데 방해가 된다.
 */
export function formatRatePct(v: Num, maxDigits = 3): string {
  if (!isNum(v)) return "—";
  return `${parseFloat((v * 100).toFixed(maxDigits))}%`;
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
