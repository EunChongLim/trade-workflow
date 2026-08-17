/** 백테스트 `diagnostics` 파싱·정규화 (.scratch/product-benchmark/issues/04 B).
 *
 *  백엔드 `_compute_diagnostics` / `_summarize_funnel`(sim_adapter.py)이 산출한
 *  진단 dict를 렌더 가능한 형태로 옮기기만 한다 — **신규 지표 계산 금지**.
 *  스펙이 요구한 전환율·손절:익절 비율만 기존 카운트에서 파생한다.
 *
 *  백엔드 스키마가 부분적으로만 존재하는 경우(거래 0건, funnel 없는 런,
 *  기능 추가 이전 런)를 전부 "그 블록만 생략"으로 흡수한다.
 */

/** 퍼널 단계 값이 **무엇을 몇 번 세는지**. 이름이 아니라 모집단이 다르면
 *  나눌 수 없다 (sim_adapter.py 가산 지점 기준):
 *  - `batch_sum`   발굴 통과 — 방문일(`interval`)마다 그 배치 통과 행 수 가산 (:708)
 *  - `daily_avg`   관심종목 — 일별 watchlist 크기의 평균 (수준 지표)
 *  - `daily_events` 타점 통과 — **매 영업일** 잔류 watchlist 전체를 다시 세어
 *    가산(:764). 한 종목이 남아 있는 날마다 중복 계수된다.
 *  - `count`       진입 — 최종 체결 거래 수 */
export type FunnelUnit = "batch_sum" | "daily_avg" | "daily_events" | "count";

export interface FunnelStage {
  /** 백엔드 funnel 키 — 렌더 key 겸 식별자. */
  key: string;
  label: string;
  value: number;
  unit: FunnelUnit;
  /** **구조적 부분집합 관계**가 성립하는 단계 대비 전환율(0..1).
   *  그런 쌍은 타점 통과 → 진입 하나뿐이라(같은 날 같은 후보 집합에서
   *  슬롯만큼 select_entries, sim_adapter.py:771) 나머지 단계는 항상 null. */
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

/** 퍼널 4단 — 스펙이 못박은 좌→우 순서 + 단위 + 전환율 분모(있으면).
 *
 *  `comparableTo`는 **부분집합이 구조적으로 보장되는 쌍**만 화이트리스트로
 *  적는다. 인접하다고 나누면 안 된다 — 발굴(방문일 배치)과 타점(영업일마다
 *  잔류 후보 재계수)은 모집단이 달라 timing/discover가 300%·315%처럼
 *  1을 넘긴다(실제 런에서 재현됨).
 */
const FUNNEL_STAGES: {
  key: string;
  label: string;
  unit: FunnelUnit;
  comparableTo?: string;
}[] = [
  { key: "discover_passes_total", label: "발굴 통과", unit: "batch_sum" },
  { key: "watchlist_avg_size", label: "관심종목", unit: "daily_avg" },
  { key: "timing_passes_total", label: "타점 통과", unit: "daily_events" },
  {
    key: "entry_count",
    label: "진입",
    unit: "count",
    // 같은 날 같은 후보 집합에서 슬롯만큼 고른 결과 ⊆ 후보 → 반드시 ≤ 100%.
    comparableTo: "timing_passes_total",
  },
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
    (s): s is (typeof FUNNEL_STAGES)[number] & { value: number } =>
      s.value !== null,
  );
  if (present.length === 0) return null;
  // 전환율은 인접 단계 체인이 아니라 **화이트리스트 쌍**에서만 나온다.
  // 나머지 단계는 "얼마나 줄었나"가 아니라 "그 층이 얼마나 일했나"를
  // 보여주는 수준(level) 지표라 비율을 붙이지 않는다.
  const stages: FunnelStage[] = present.map((s) => {
    const from = s.comparableTo
      ? present.find((p) => p.key === s.comparableTo)
      : undefined;
    const usable = from !== undefined && from.value !== 0;
    return {
      key: s.key,
      label: s.label,
      value: s.value,
      unit: s.unit,
      conversion: usable ? s.value / from.value : null,
      conversionFrom: usable ? from.label : null,
    };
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
