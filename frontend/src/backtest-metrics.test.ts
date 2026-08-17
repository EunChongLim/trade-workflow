import { describe, expect, it } from "vitest";

import {
  asAssumptions,
  asDrawdownEvents,
  asExperiment,
  asMetrics,
  asMonthlyReturns,
  costShareOfTakeProfit,
  experimentLabel,
  formatBasisAssumption,
  formatDrawdownDays,
  formatEntryRule,
  formatNumber,
  formatPeriod,
  formatPct,
  formatPoints,
  formatRatePct,
  formatWon,
  hasBenchmark,
  isLegacyMetrics,
  monthlyYearRows,
  overfitWarnings,
  roundTripCostPct,
  type Assumptions,
} from "./backtest-metrics";

describe("asMetrics — 거래 행에서 metrics 추출", () => {
  it("metrics dict가 있으면 그대로 반환", () => {
    const m = asMetrics({ metrics: { total_return: 0.1, metrics_version: 2 } });
    expect(m?.total_return).toBe(0.1);
  });

  it("metrics가 없으면 null", () => {
    expect(asMetrics({ ticker: "005930" })).toBeNull();
  });
});

describe("isLegacyMetrics — v1/v2 분기", () => {
  it("지표는 있는데 metrics_version이 없으면 v1(구버전)", () => {
    expect(isLegacyMetrics({ total_return: 0.1 })).toBe(true);
  });

  it("metrics_version=2면 신버전", () => {
    expect(isLegacyMetrics({ total_return: 0.1, metrics_version: 2 })).toBe(
      false,
    );
  });

  it("지표가 아예 없는 런(거래 0건·Trade 노드 없음)은 구버전이 아니다", () => {
    // 오늘 돌린 0거래 런에 "구버전 지표" 배지를 달면 배지가 늑대소년이 된다
    expect(isLegacyMetrics({ total_return: null })).toBe(false);
    expect(isLegacyMetrics({})).toBe(false);
    expect(isLegacyMetrics(null)).toBe(false);
  });
});

describe("포맷터 — 정의 불가(None/undefined)는 꾸미지 않고 —", () => {
  it("formatPct", () => {
    expect(formatPct(0.1234)).toBe("12.34%");
    expect(formatPct(-0.05, 1)).toBe("-5.0%");
    expect(formatPct(null)).toBe("—");
    expect(formatPct(undefined)).toBe("—");
  });

  it("formatNumber", () => {
    expect(formatNumber(1.2345)).toBe("1.23");
    expect(formatNumber(2.5, 1)).toBe("2.5");
    expect(formatNumber(null)).toBe("—");
    expect(formatNumber(Number.POSITIVE_INFINITY)).toBe("—");
  });

  it("formatWon", () => {
    expect(formatWon(1234567.4)).toBe("1,234,567원");
    expect(formatWon(null)).toBe("—");
  });

  it("formatRatePct — 요율은 군더더기 0 없이", () => {
    expect(formatRatePct(0.00015)).toBe("0.015%");
    expect(formatRatePct(0.002)).toBe("0.2%");
    expect(formatRatePct(0)).toBe("0%");
    expect(formatRatePct(null)).toBe("—");
  });

  it("formatPoints — 코스피 대비는 부호 붙은 %p", () => {
    expect(formatPoints(0.0312)).toBe("+3.1%p");
    expect(formatPoints(-0.0312)).toBe("-3.1%p");
    expect(formatPoints(null)).toBe("—");
  });
});

describe("hasBenchmark — 지수 조회 실패 런은 벤치마크 카드 숨김", () => {
  it("benchmark_return이 있으면 true", () => {
    expect(hasBenchmark({ benchmark_return: 0.08 })).toBe(true);
  });

  it("없으면 false", () => {
    expect(hasBenchmark({ total_return: 0.1 })).toBe(false);
    expect(hasBenchmark(null)).toBe(false);
  });
});

// ── 가정 고지 배너 (.scratch/product-benchmark/issues/03 B) ──

const BASE: Assumptions = {
  commission_pct: 0.00015,
  tax_pct: 0.002,
  slippage_pct: 0,
  entry_rule: "next_day_open",
  entry_limit_pct: null,
  take_profit_pct: 0.05,
};

describe("asAssumptions — 배너 값의 출처는 결과 데이터뿐", () => {
  it("metrics.assumptions가 있으면 그대로 반환", () => {
    expect(asAssumptions({ assumptions: BASE })?.tax_pct).toBe(0.002);
  });

  it("assumptions가 없는 런(구버전 기록)은 null — 배너를 지어내지 않는다", () => {
    expect(asAssumptions({ total_return: 0.1 })).toBeNull();
    expect(asAssumptions(null)).toBeNull();
  });

  it("숫자여야 할 자리가 숫자가 아니면 null", () => {
    expect(asAssumptions({ assumptions: { commission_pct: "0.00015" } })).toBeNull();
  });
});

describe("roundTripCostPct — 수수료 ×2 · 세금 ×1 · 슬리피지 ×2", () => {
  it("슬리피지 0이면 왕복 0.23%", () => {
    expect(roundTripCostPct(BASE)).toBeCloseTo(0.0023, 10);
  });

  it("편도 슬리피지 0.1%를 더하면 왕복 0.43%", () => {
    expect(roundTripCostPct({ ...BASE, slippage_pct: 0.001 })).toBeCloseTo(
      0.0043,
      10,
    );
  });
});

describe("costShareOfTakeProfit — 익절 목표의 몇 %가 비용인가", () => {
  it("익절 5% · 왕복 0.23% → 4.6%", () => {
    expect(costShareOfTakeProfit(BASE)).toBeCloseTo(0.046, 10);
  });

  it("익절 목표가 없거나 0이면 null (0으로 나누지 않는다)", () => {
    expect(costShareOfTakeProfit({ ...BASE, take_profit_pct: null })).toBeNull();
    expect(costShareOfTakeProfit({ ...BASE, take_profit_pct: 0 })).toBeNull();
  });
});

describe("formatEntryRule — 규칙 코드를 사람 말로", () => {
  it("next_day_open / next_day_close", () => {
    expect(formatEntryRule(BASE)).toBe("익일 시가 체결");
    expect(formatEntryRule({ ...BASE, entry_rule: "next_day_close" })).toBe(
      "익일 종가 체결",
    );
  });

  it("limit_price는 기준 비율까지 붙인다", () => {
    expect(
      formatEntryRule({
        ...BASE,
        entry_rule: "limit_price",
        entry_limit_pct: -0.02,
      }),
    ).toBe("익일 지정가 체결 (시가 대비 -2.00%)");
  });

  it("모르는 규칙은 원문 그대로 — 사람 말인 척하지 않는다", () => {
    expect(formatEntryRule({ ...BASE, entry_rule: "vwap" })).toBe("vwap");
  });
});

describe("formatBasisAssumption — 지표 기준을 사람 말로", () => {
  it("slot은 균등분할 가정임을 밝힌다", () => {
    expect(formatBasisAssumption("slot")).toContain("슬롯 균등분할 가정");
    expect(formatBasisAssumption("slot")).toContain("현금제약 미반영");
  });

  it("capital은 현금계좌 기준", () => {
    expect(formatBasisAssumption("capital")).toContain("현금계좌");
  });

  it("basis가 없으면 null", () => {
    expect(formatBasisAssumption(undefined)).toBeNull();
  });
});

// ── 월별 표 · 드로다운 표 · 과최적화 경고 (.scratch/product-benchmark/issues/06) ──

describe("monthlyYearRows — 연(행) × 12월 + 연간 합계", () => {
  const monthly = {
    "2023": { "01": 0.05, "02": -0.02, "12": 0.01, YTD: 0.04 },
    "2024": { "01": 0.1, YTD: 0.1 },
  };

  it("연도 오름차순으로 12칸을 채운다 (빠진 달은 0)", () => {
    const rows = monthlyYearRows(monthly);
    expect(rows.map((r) => r.year)).toEqual(["2023", "2024"]);
    expect(rows[0].months).toHaveLength(12);
    expect(rows[0].months[0]).toBe(0.05);
    expect(rows[0].months[1]).toBe(-0.02);
    expect(rows[0].months[5]).toBe(0); // 값 없는 달도 0 — 열이 어긋나지 않는다
    expect(rows[0].ytd).toBe(0.04);
  });

  it("벤치마크가 있으면 같은 연도 행에 병기값을 싣는다", () => {
    const rows = monthlyYearRows(monthly, { "2023": { "01": 0.03, YTD: 0.02 } });
    expect(rows[0].benchmarkMonths?.[0]).toBe(0.03);
    expect(rows[0].benchmarkYtd).toBe(0.02);
    expect(rows[1].benchmarkMonths).toBeUndefined(); // 없는 해는 병기 없음
  });

  it("빈 입력이면 빈 배열", () => {
    expect(monthlyYearRows({})).toEqual([]);
    expect(monthlyYearRows(null)).toEqual([]);
  });
});

describe("asMonthlyReturns / asDrawdownEvents / asExperiment", () => {
  it("없는 키는 null — 지어내지 않는다", () => {
    expect(asMonthlyReturns({ total_return: 0.1 })).toBeNull();
    expect(asDrawdownEvents({ total_return: 0.1 })).toEqual([]);
    expect(asExperiment({ total_return: 0.1 })).toBeNull();
  });

  // 이 헬퍼들은 캐스트다 — 값을 되읽는 왕복 단언은 거의 항등식이라 아무것도
  // 못 잡는다. 진짜 계약은 **거르는 쪽**(잘못된 모양이 통과하면 하위 뷰가 죽는다)과
  // **복사하지 않는다**는 것.
  it("모양이 틀린 값은 거른다 — 배열·원시값·null이 dict인 척 통과하지 못한다", () => {
    for (const bad of [null, undefined, [], [1, 2], "x", 3, true]) {
      expect(asMonthlyReturns({ monthly_returns: bad })).toBeNull();
    }
    for (const bad of [null, undefined, {}, { index: "3" }, "x", 3]) {
      expect(asExperiment({ experiment: bad })).toBeNull();
    }
    for (const bad of [null, undefined, {}, "x", 3]) {
      expect(asDrawdownEvents({ drawdown_events: bad })).toEqual([]);
    }
  });

  it("통과시킬 때는 같은 객체를 그대로 넘긴다 (복사하면 참조 비교가 깨진다)", () => {
    const monthly = { "2024": { "01": 0.1 } };
    expect(asMonthlyReturns({ monthly_returns: monthly })).toBe(monthly);
    const events = [{ peak_date: "2024-01-02" }];
    expect(asDrawdownEvents({ drawdown_events: events })).toBe(events);
    const experiment = { index: 3, in_sample_repeat: 2 };
    expect(asExperiment({ experiment })).toBe(experiment);
  });
});

describe("overfitWarnings — 차단하지 않고 세어주기만", () => {
  const v2 = { metrics_version: 2, trade_count: 100, sharpe_ratio: 1.2 };

  it("거래 30건 미만이면 표본 부족", () => {
    const w = overfitWarnings({ ...v2, trade_count: 12 });
    expect(w.map((x) => x.id)).toContain("sample");
    expect(w[0].label).toContain("12건");
  });

  it("연율화 샤프 > 3이면 과최적화 의심", () => {
    const w = overfitWarnings({ ...v2, sharpe_ratio: 4.2 });
    expect(w.map((x) => x.id)).toContain("sharpe");
  });

  it("v1 런의 샤프에는 적용하지 않는다 — 옛 샤프는 다른 자", () => {
    const w = overfitWarnings({ total_return: 0.1, trade_count: 100, sharpe_ratio: 9 });
    expect(w.map((x) => x.id)).not.toContain("sharpe");
  });

  it("같은 구간 반복 2회 이상이면 OOS 미검증", () => {
    const w = overfitWarnings(v2, 3);
    const badge = w.find((x) => x.id === "in-sample");
    expect(badge?.label).toContain("3회");
  });

  it("깨끗한 런은 경고 없음", () => {
    expect(overfitWarnings(v2, 1)).toEqual([]);
  });
});

describe("formatPeriod / experimentLabel", () => {
  it("기간은 start~end, 없으면 —", () => {
    expect(formatPeriod("2023-01-02", "2024-12-30")).toBe("2023-01-02 ~ 2024-12-30");
    expect(formatPeriod(null, null)).toBe("—");
  });

  it("순번 배지는 '이 캔버스에서 N번째 백테스트'", () => {
    expect(experimentLabel(7)).toBe("이 캔버스에서 7번째 백테스트");
    expect(experimentLabel(0)).toBeNull();
  });
});

describe("formatDrawdownDays — 미회복 구간", () => {
  it("회복 소요일이 없으면 '미회복'", () => {
    expect(formatDrawdownDays(null)).toBe("미회복");
    expect(formatDrawdownDays(12)).toBe("12일");
  });
});
