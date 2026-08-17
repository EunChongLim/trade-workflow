/** 백테스트 `diagnostics` 파싱·정규화 (.scratch/product-benchmark/issues/04 B).
 *
 *  백엔드 `_compute_diagnostics` / `_summarize_funnel`(sim_adapter.py)이 산출한
 *  진단 dict를 렌더 가능한 형태로 옮기기만 한다 — **신규 지표 계산 금지**.
 *  스펙이 요구한 전환율·손절:익절 비율만 기존 카운트에서 파생한다.
 *
 *  백엔드 스키마가 부분적으로만 존재하는 경우(거래 0건, funnel 없는 런,
 *  기능 추가 이전 런)를 전부 "그 블록만 생략"으로 흡수한다.
 */

/** 퍼널 단계 값의 단위 — 서로 다른 단위끼리 나누면 "전환율 315%"가 나온다.
 *  period_sum = 기간 합(연인원) · daily_avg = 일평균 크기 · count = 최종 체결 수. */
export type FunnelUnit = "period_sum" | "daily_avg" | "count";

export interface FunnelStage {
  /** 백엔드 funnel 키 — 렌더 key 겸 식별자. */
  key: string;
  label: string;
  value: number;
  unit: FunnelUnit;
  /** **비교 가능한** 직전 단계 대비 전환율(0..1).
   *  일평균 단계(관심종목)는 기간 합과 단위가 달라 체인에서 빠지므로
   *  자기 자신도 null이고, 다음 단계의 분모도 되지 않는다. */
  conversion: number | null;
  /** 그 전환율의 분모가 된 단계 라벨 — "무엇 대비"인지 화면에 밝힌다. */
  conversionFrom: string | null;
}

export interface FunnelSummary {
  stages: FunnelStage[];
  /** watchlist 최대 크기 — 막대 4단에는 안 들어가고 보조 문구로. */
  watchlistMaxSize: number | null;
  /** 슬롯이 꽉 차 진입 못한 날 수. */
  slotBlockedDays: number | null;
}

export interface ExitBreakdownRow {
  reason: string;
  label: string;
  count: number;
  avgReturn: number;
}

export interface ExitSummary {
  rows: ExitBreakdownRow[];
  total: number;
  stopLossCount: number;
  takeProfitCount: number;
}

export interface PayoffSummary {
  winCount: number;
  lossCount: number;
  avgWinPct: number;
  avgLossPct: number;
  payoffRatio: number;
}

export interface QuarterRow {
  quarter: string;
  tradeCount: number;
  avgReturn: number;
}

export interface DiagnosticsSummary {
  funnel: FunnelSummary | null;
  exits: ExitSummary | null;
  payoff: PayoffSummary | null;
  /** 빈 배열이면 분기 블록 생략. */
  quarters: QuarterRow[];
}

/** 백엔드 `ExitReason` Literal(rule_engine.py)과 1:1. 모르는 값은 원문 노출. */
export const EXIT_REASON_LABELS: Record<string, string> = {
  stop_loss: "손절",
  take_profit: "익절",
  time: "보유기간 만료",
  end_of_data: "기간 종료",
  account_block: "계좌 차단기",
  ma_break: "이평선 이탈",
  volatility_exit: "변동성 이탈",
  disaster_stop: "재해 손절",
};

/** 퍼널 4단 — 스펙이 못박은 좌→우 순서 + 각 단계의 단위. */
const FUNNEL_STAGES: { key: string; label: string; unit: FunnelUnit }[] = [
  { key: "discover_passes_total", label: "발굴 통과", unit: "period_sum" },
  { key: "watchlist_avg_size", label: "관심종목", unit: "daily_avg" },
  { key: "timing_passes_total", label: "타점 통과", unit: "period_sum" },
  { key: "entry_count", label: "진입", unit: "count" },
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** 결과 rows에 백테스트 진단이 실려 있는가 (첫 행만 본다 — 전 행 동일 dict). */
export function hasDiagnostics(rows: Record<string, unknown>[]): boolean {
  return rows.length > 0 && isRecord(rows[0].diagnostics);
}

function parseFunnel(raw: unknown): FunnelSummary | null {
  if (!isRecord(raw)) return null;
  const present = FUNNEL_STAGES.map((s) => ({ ...s, value: num(raw[s.key]) })).filter(
    (s): s is { key: string; label: string; unit: FunnelUnit; value: number } =>
      s.value !== null,
  );
  if (present.length === 0) return null;
  // 전환율 체인은 **단위가 비교 가능한 단계**만 잇는다. 일평균(관심종목)은
  // 기간 합과 단위가 달라 건너뛴다 — 안 그러면 타점/관심종목 = 315% 같은
  // "깔때기가 불어나는" 숫자가 나온다(실데이터 1030·21.875·69·37).
  // 그래서 타점 통과의 분모는 직전 행이 아니라 발굴 통과다.
  let prevComparable: { label: string; value: number } | null = null;
  const stages: FunnelStage[] = present.map((s) => {
    if (s.unit === "daily_avg") {
      return { ...s, conversion: null, conversionFrom: null };
    }
    const usable = prevComparable !== null && prevComparable.value !== 0;
    const stage: FunnelStage = {
      ...s,
      conversion: usable ? s.value / prevComparable!.value : null,
      conversionFrom: usable ? prevComparable!.label : null,
    };
    prevComparable = { label: s.label, value: s.value };
    return stage;
  });
  return {
    stages,
    watchlistMaxSize: num(raw.watchlist_max_size),
    slotBlockedDays: num(raw.slot_blocked_days),
  };
}

function parseExits(raw: unknown): ExitSummary | null {
  if (!isRecord(raw)) return null;
  const rows: ExitBreakdownRow[] = [];
  for (const [reason, entry] of Object.entries(raw)) {
    if (!isRecord(entry)) continue;
    const count = num(entry.count);
    const avgReturn = num(entry.avg_return);
    if (count === null || avgReturn === null) continue;
    rows.push({
      reason,
      label: EXIT_REASON_LABELS[reason] ?? reason,
      count,
      avgReturn,
    });
  }
  if (rows.length === 0) return null;
  // 건수 내림차순(동점은 사유 사전순) — 표시 순서일 뿐 계산 아님.
  rows.sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason));
  return {
    rows,
    total: rows.reduce((acc, r) => acc + r.count, 0),
    stopLossCount: rows.find((r) => r.reason === "stop_loss")?.count ?? 0,
    takeProfitCount: rows.find((r) => r.reason === "take_profit")?.count ?? 0,
  };
}

function parsePayoff(raw: unknown): PayoffSummary | null {
  if (!isRecord(raw)) return null;
  const winCount = num(raw.win_count);
  const lossCount = num(raw.loss_count);
  const avgWinPct = num(raw.avg_win_pct);
  const avgLossPct = num(raw.avg_loss_pct);
  const payoffRatio = num(raw.payoff_ratio);
  if (
    winCount === null ||
    lossCount === null ||
    avgWinPct === null ||
    avgLossPct === null ||
    payoffRatio === null
  ) {
    return null;
  }
  return { winCount, lossCount, avgWinPct, avgLossPct, payoffRatio };
}

function parseQuarters(raw: unknown): QuarterRow[] {
  if (!isRecord(raw)) return [];
  const rows: QuarterRow[] = [];
  for (const [quarter, entry] of Object.entries(raw)) {
    if (!isRecord(entry)) continue;
    const tradeCount = num(entry.trade_count);
    const avgReturn = num(entry.avg_return);
    if (tradeCount === null || avgReturn === null) continue;
    rows.push({ quarter, tradeCount, avgReturn });
  }
  // 백엔드도 정렬해 내지만 dict 순서를 신뢰하지 않는다 ("2023Q1" 사전순 = 시간순).
  rows.sort((a, b) => a.quarter.localeCompare(b.quarter));
  return rows;
}

/** 진단 dict → 렌더 모델. 쓸 블록이 하나도 없으면 null (빈 화면 대신 생략). */
export function parseDiagnostics(value: unknown): DiagnosticsSummary | null {
  if (!isRecord(value)) return null;
  const summary: DiagnosticsSummary = {
    funnel: parseFunnel(value.funnel),
    exits: parseExits(value.exit_breakdown),
    payoff: parsePayoff(value.payoff),
    quarters: parseQuarters(value.quarter_breakdown),
  };
  const empty =
    summary.funnel === null &&
    summary.exits === null &&
    summary.payoff === null &&
    summary.quarters.length === 0;
  return empty ? null : summary;
}
