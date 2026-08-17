import { describe, expect, it } from "vitest";

import {
  asMetrics,
  formatNumber,
  formatPct,
  formatPoints,
  formatWon,
  hasBenchmark,
  isLegacyMetrics,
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
