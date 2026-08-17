import { describe, expect, it } from "vitest";

import {
  hasDiagnostics,
  parseDiagnostics,
  type DiagnosticsSummary,
} from "./diagnostics";

/** 백엔드 `_compute_diagnostics` + `_summarize_funnel` 산출 형태 (sim_adapter.py). */
const FULL = {
  exit_breakdown: {
    stop_loss: { count: 66, avg_return: -0.0512 },
    take_profit: { count: 70, avg_return: 0.0483 },
    time: { count: 12, avg_return: 0.0021 },
  },
  payoff: {
    win_count: 72,
    loss_count: 76,
    avg_win_pct: 0.0471,
    avg_loss_pct: -0.0498,
    payoff_ratio: 0.9458,
  },
  quarter_breakdown: {
    "2023Q1": { trade_count: 40, avg_return: 0.012 },
    "2023Q2": { trade_count: 30, avg_return: -0.004 },
  },
  funnel: {
    discover_passes_total: 4000,
    timing_passes_total: 400,
    slot_blocked_days: 7,
    watchlist_avg_size: 20,
    watchlist_max_size: 55,
    entry_count: 148,
  },
};

function parsed(value: unknown): DiagnosticsSummary {
  const d = parseDiagnostics(value);
  if (d === null) throw new Error("parseDiagnostics가 null을 반환했다");
  return d;
}

describe("parseDiagnostics — 퍼널", () => {
  it("4단계를 스펙 순서대로 만들고 단위를 붙인다", () => {
    const { funnel } = parsed(FULL);
    expect(funnel?.stages.map((s) => s.key)).toEqual([
      "discover_passes_total",
      "watchlist_avg_size",
      "timing_passes_total",
      "entry_count",
    ]);
    expect(funnel?.stages.map((s) => s.value)).toEqual([4000, 20, 400, 148]);
    expect(funnel?.stages.map((s) => s.unit)).toEqual([
      "period_sum",
      "daily_avg",
      "period_sum",
      "count",
    ]);
  });

  it("전환율은 단위가 비교 가능한 단계끼리만 — 일평균 단계는 체인에서 빠진다", () => {
    const { funnel } = parsed(FULL);
    const stages = funnel!.stages;
    expect(stages[0].conversion).toBeNull(); // 발굴 = 체인 시작
    expect(stages[1].conversion).toBeNull(); // 관심종목 = 일평균(수준)
    // 타점의 분모는 직전 행(관심종목)이 아니라 발굴 통과.
    expect(stages[2].conversion).toBeCloseTo(400 / 4000, 10);
    expect(stages[2].conversionFrom).toBe("발굴 통과");
    expect(stages[3].conversion).toBeCloseTo(148 / 400, 10);
    expect(stages[3].conversionFrom).toBe("타점 통과");
  });

  it("실데이터 회귀 — 단위 혼합이 만들던 '전환율 315%'가 다시는 안 나온다", () => {
    // backend/.cache/run_history.jsonl에 실제로 저장된 funnel 값.
    const { funnel } = parsed({
      funnel: {
        discover_passes_total: 1030,
        watchlist_avg_size: 21.875,
        timing_passes_total: 69,
        entry_count: 37,
      },
    });
    const conversions = funnel!.stages.map((s) => s.conversion);
    expect(conversions[0]).toBeNull();
    expect(conversions[1]).toBeNull();
    expect(conversions[2]).toBeCloseTo(69 / 1030, 10); // 6.70%
    expect(conversions[3]).toBeCloseTo(37 / 69, 10); // 53.62%
    // 깔때기는 좁아지기만 한다 — 100%를 넘는 전환율은 존재할 수 없다.
    expect(conversions.every((c) => c === null || c <= 1)).toBe(true);
  });

  it("슬롯 차단일·watchlist 최대치를 별도로 실어 나른다", () => {
    const { funnel } = parsed(FULL);
    expect(funnel?.slotBlockedDays).toBe(7);
    expect(funnel?.watchlistMaxSize).toBe(55);
  });

  it("비교 가능한 직전 단계가 0이면 전환율은 null (0 나눗셈 회피)", () => {
    const { funnel } = parsed({
      funnel: {
        discover_passes_total: 0,
        watchlist_avg_size: 0,
        timing_passes_total: 0,
        entry_count: 0,
      },
    });
    expect(funnel?.stages.every((s) => s.conversion === null)).toBe(true);
  });

  it("funnel이 없으면 funnel 블록만 null (다른 블록은 살아남는다)", () => {
    const { exit_breakdown, payoff, quarter_breakdown } = FULL;
    const d = parsed({ exit_breakdown, payoff, quarter_breakdown });
    expect(d.funnel).toBeNull();
    expect(d.exits).not.toBeNull();
    expect(d.payoff).not.toBeNull();
  });

  it("funnel 키가 일부만 있으면 있는 단계만 남긴다", () => {
    const { funnel } = parsed({
      funnel: { discover_passes_total: 100, entry_count: 3 },
    });
    expect(funnel?.stages.map((s) => s.key)).toEqual([
      "discover_passes_total",
      "entry_count",
    ]);
    expect(funnel?.slotBlockedDays).toBeNull();
    expect(funnel?.watchlistMaxSize).toBeNull();
  });
});

describe("parseDiagnostics — 청산 사유 분포", () => {
  it("건수 내림차순으로 정렬하고 합계·손절·익절 건수를 요약한다", () => {
    const { exits } = parsed(FULL);
    expect(exits?.rows.map((r) => r.reason)).toEqual([
      "take_profit",
      "stop_loss",
      "time",
    ]);
    expect(exits?.total).toBe(148);
    expect(exits?.stopLossCount).toBe(66);
    expect(exits?.takeProfitCount).toBe(70);
  });

  it("알려진 사유는 한국어 라벨, 모르는 사유는 원문 그대로", () => {
    const { exits } = parsed({
      exit_breakdown: {
        stop_loss: { count: 1, avg_return: -0.05 },
        weird_reason: { count: 1, avg_return: 0.01 },
      },
    });
    const labels = Object.fromEntries(
      (exits?.rows ?? []).map((r) => [r.reason, r.label]),
    );
    expect(labels.stop_loss).toBe("손절");
    expect(labels.weird_reason).toBe("weird_reason");
  });

  it("exit_breakdown이 비었으면 exits는 null", () => {
    expect(parsed({ exit_breakdown: {}, payoff: FULL.payoff }).exits).toBeNull();
  });
});

describe("parseDiagnostics — 손익비 / 분기별", () => {
  it("payoff 숫자를 그대로 옮긴다 (재계산 없음)", () => {
    const { payoff } = parsed(FULL);
    expect(payoff).toEqual({
      winCount: 72,
      lossCount: 76,
      avgWinPct: 0.0471,
      avgLossPct: -0.0498,
      payoffRatio: 0.9458,
    });
  });

  it("payoff 필드가 숫자가 아니면 0으로 대체하지 않고 블록을 생략한다", () => {
    expect(parsed({ payoff: { win_count: "많음" }, exit_breakdown: FULL.exit_breakdown }).payoff).toBeNull();
  });

  it("분기 표는 분기명 오름차순", () => {
    const { quarters } = parsed({
      quarter_breakdown: {
        "2023Q2": { trade_count: 30, avg_return: -0.004 },
        "2023Q1": { trade_count: 40, avg_return: 0.012 },
      },
    });
    expect(quarters.map((q) => q.quarter)).toEqual(["2023Q1", "2023Q2"]);
    expect(quarters[0]).toEqual({
      quarter: "2023Q1",
      tradeCount: 40,
      avgReturn: 0.012,
    });
  });
});

describe("parseDiagnostics — 부분/빈 스키마", () => {
  it("객체가 아니면 null", () => {
    expect(parseDiagnostics(null)).toBeNull();
    expect(parseDiagnostics(undefined)).toBeNull();
    expect(parseDiagnostics("{}")).toBeNull();
    expect(parseDiagnostics([1, 2])).toBeNull();
  });

  it("거래 0건(모든 블록이 비어 있음)이면 null — 빈 화면 대신 생략", () => {
    expect(
      parseDiagnostics({
        exit_breakdown: {},
        payoff: {
          win_count: 0,
          loss_count: 0,
          avg_win_pct: 0,
          avg_loss_pct: 0,
          payoff_ratio: 0,
        },
        quarter_breakdown: {},
      }),
    ).not.toBeNull(); // payoff는 유효한 숫자 블록이므로 남는다
    expect(parseDiagnostics({ exit_breakdown: {}, quarter_breakdown: {} })).toBeNull();
  });

  it("망가진 행(숫자가 아닌 count)은 조용히 건너뛴다", () => {
    const { exits } = parsed({
      exit_breakdown: {
        stop_loss: { count: 3, avg_return: -0.05 },
        broken: { count: null, avg_return: 0.1 },
        alsoBroken: "nope",
      },
    });
    expect(exits?.rows.map((r) => r.reason)).toEqual(["stop_loss"]);
  });
});

describe("hasDiagnostics", () => {
  it("첫 행에 diagnostics 객체가 있으면 true", () => {
    expect(hasDiagnostics([{ diagnostics: FULL }])).toBe(true);
  });

  it("행이 없거나 diagnostics가 없거나 객체가 아니면 false", () => {
    expect(hasDiagnostics([])).toBe(false);
    expect(hasDiagnostics([{ ticker: "005930" }])).toBe(false);
    expect(hasDiagnostics([{ diagnostics: "…" }])).toBe(false);
    expect(hasDiagnostics([{ diagnostics: [] }])).toBe(false);
  });
});
