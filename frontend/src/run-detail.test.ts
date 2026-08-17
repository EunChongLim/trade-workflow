import { describe, expect, it } from "vitest";

import {
  buildEquityOverlay,
  buildMetricComparison,
  diffTradeTickers,
  toggleCompareSelection,
  tradeTableColumns,
} from "./run-detail";

describe("tradeTableColumns — 과거 런 거래 테이블 컬럼 도출", () => {
  it("uses first-row key order and unions later keys", () => {
    const rows = [
      { ticker: "005930", return_pct: 0.05 },
      { ticker: "000660", return_pct: -0.03, exit_reason: "stop" },
    ];
    expect(tradeTableColumns(rows)).toEqual([
      "ticker",
      "return_pct",
      "exit_reason",
    ]);
  });

  it("skips nested object/array columns but keeps null", () => {
    const rows = [
      { ticker: "A", meta: { x: 1 }, tags: [1, 2], note: null },
    ];
    expect(tradeTableColumns(rows)).toEqual(["ticker", "note"]);
  });

  it("returns empty for no rows", () => {
    expect(tradeTableColumns([])).toEqual([]);
  });
});

describe("toggleCompareSelection — 정확히 2개까지만 선택", () => {
  it("빈 선택에서 하나 고르면 그 하나", () => {
    expect(toggleCompareSelection([], "r1")).toEqual(["r1"]);
  });

  it("같은 런을 다시 고르면 해제된다", () => {
    expect(toggleCompareSelection(["r1", "r2"], "r1")).toEqual(["r2"]);
  });

  it("3번째를 고르면 가장 오래된 선택이 풀린다 (선택 자체를 막지 않는다)", () => {
    expect(toggleCompareSelection(["r1", "r2"], "r3")).toEqual(["r2", "r3"]);
  });

  it("2개를 넘는 선택은 어떤 순서로 눌러도 유지되지 않는다", () => {
    let sel: string[] = [];
    for (const id of ["a", "b", "c", "d"]) sel = toggleCompareSelection(sel, id);
    expect(sel).toEqual(["c", "d"]);
  });
});

// metrics v2 = 일별 MTM 곡선 기반, v1(metrics_version 없음) = 이벤트축 산술합.
const V2_A = {
  metrics_version: 2,
  total_return: 0.1,
  cagr: 0.08,
  max_drawdown: -0.1,
  sharpe_ratio: 1.2,
  win_rate: 0.5,
  trade_count: 40,
};
const V2_B = {
  metrics_version: 2,
  total_return: 0.15,
  cagr: 0.11,
  max_drawdown: -0.2,
  sharpe_ratio: 1.5,
  win_rate: 0.45,
  trade_count: 60,
};
const V1 = {
  total_return: 0.2,
  max_drawdown: -0.05,
  sharpe_ratio: 0.01,
  win_rate: 0.48,
  trade_count: 37,
};

function rowOf(rows: ReturnType<typeof buildMetricComparison>, key: string) {
  const row = rows.find((r) => r.key === key);
  if (!row) throw new Error(`행 없음: ${key}`);
  return row;
}

describe("buildMetricComparison — 지표 3열(A·B·차이)", () => {
  it("v2끼리는 차이를 B − A로 낸다", () => {
    const rows = buildMetricComparison(V2_A, V2_B);
    const tr = rowOf(rows, "total_return");
    expect(tr.a).toBe(0.1);
    expect(tr.b).toBe(0.15);
    expect(tr.diff).toBeCloseTo(0.05, 10);
    expect(tr.incomparable).toBe(false);
  });

  it("한쪽이 v1 런이면 v2 정의 지표는 '비교 불가' — 차이를 내지 않는다", () => {
    const rows = buildMetricComparison(V1, V2_B);
    expect(rowOf(rows, "total_return").incomparable).toBe(true);
    expect(rowOf(rows, "total_return").diff).toBeNull();
    expect(rowOf(rows, "max_drawdown").incomparable).toBe(true);
    expect(rowOf(rows, "sharpe_ratio").incomparable).toBe(true);
    // 값 자체는 남긴다 — 각 런의 사실이므로 지우지 않고 회색으로만 표시.
    expect(rowOf(rows, "total_return").a).toBe(0.2);
  });

  it("정의가 안 바뀐 거래 집계는 v1이 섞여도 비교 가능", () => {
    const rows = buildMetricComparison(V1, V2_B);
    expect(rowOf(rows, "trade_count").incomparable).toBe(false);
    expect(rowOf(rows, "trade_count").diff).toBe(23);
    expect(rowOf(rows, "win_rate").incomparable).toBe(false);
  });

  it("한쪽에 값이 없으면 차이는 null (0으로 지어내지 않는다)", () => {
    const rows = buildMetricComparison(V2_A, { ...V2_B, cagr: undefined });
    expect(rowOf(rows, "cagr").b).toBeNull();
    expect(rowOf(rows, "cagr").diff).toBeNull();
  });

  it("metrics가 아예 없는 런(거래 0건)도 터지지 않고 전 행이 —", () => {
    const rows = buildMetricComparison(null, null);
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.every((r) => r.a === null && r.b === null && r.diff === null)).toBe(
      true,
    );
  });

  it("벤치마크 초과수익 행이 있다", () => {
    const rows = buildMetricComparison(
      { ...V2_A, excess_cagr: 0.03 },
      { ...V2_B, excess_cagr: -0.01 },
    );
    const ex = rowOf(rows, "excess_cagr");
    expect(ex.format).toBe("points");
    expect(ex.diff).toBeCloseTo(-0.04, 10);
  });
});

const A_TRADES = [
  { ticker: "005930", name: "삼성전자", return_pct: 0.05 },
  { ticker: "005930", name: "삼성전자", return_pct: -0.01 },
  { ticker: "000660", name: "SK하이닉스", return_pct: 0.1 },
];
const B_TRADES = [
  { ticker: "005930", name: "삼성전자", return_pct: 0.03 },
  { ticker: "035720", name: "카카오", return_pct: -0.04 },
];

describe("diffTradeTickers — 거래 종목 diff", () => {
  it("A만·B만·공통을 구분한다", () => {
    const rows = diffTradeTickers(A_TRADES, B_TRADES);
    const bySide = Object.fromEntries(rows.map((r) => [r.ticker, r.side]));
    expect(bySide["000660"]).toBe("a-only");
    expect(bySide["035720"]).toBe("b-only");
    expect(bySide["005930"]).toBe("both");
  });

  it("종목별 각 런의 수익률을 병기한다 (여러 건이면 평균)", () => {
    const rows = diffTradeTickers(A_TRADES, B_TRADES);
    const samsung = rows.find((r) => r.ticker === "005930")!;
    expect(samsung.aReturn).toBeCloseTo(0.02, 10);
    expect(samsung.bReturn).toBeCloseTo(0.03, 10);
    expect(samsung.aCount).toBe(2);
    expect(samsung.bCount).toBe(1);
  });

  it("한쪽에만 있는 종목의 반대편 수익률은 null (0이 아니다)", () => {
    const rows = diffTradeTickers(A_TRADES, B_TRADES);
    expect(rows.find((r) => r.ticker === "000660")!.bReturn).toBeNull();
  });

  it("A만 → B만 → 공통 순으로 정렬한다", () => {
    const rows = diffTradeTickers(A_TRADES, B_TRADES);
    expect(rows.map((r) => r.side)).toEqual(["a-only", "b-only", "both"]);
  });

  it("종목명은 있는 쪽에서 가져오고 없으면 null", () => {
    const rows = diffTradeTickers([{ ticker: "123456" }], []);
    expect(rows[0].name).toBeNull();
  });

  it("거래가 없는 런끼리는 빈 목록", () => {
    expect(diffTradeTickers([], [])).toEqual([]);
  });
});

const CURVE_A = [
  { date: "2024-01-02", equity: 100, cumulative_return: 0, drawdown: 0, benchmark_equity: 100 },
  { date: "2024-01-04", equity: 110, cumulative_return: 0.1, drawdown: 0, benchmark_equity: 105 },
];
const CURVE_B = [
  { date: "2024-01-03", equity: 100, cumulative_return: 0, drawdown: 0 },
  { date: "2024-01-05", equity: 90, cumulative_return: -0.1, drawdown: -0.1 },
];

describe("buildEquityOverlay — 자본곡선 오버레이", () => {
  it("두 곡선을 공통 날짜 축(0~1)에 올린다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B)!;
    expect(o.a[0].x).toBe(0); // 01-02 = 전체 구간 시작
    expect(o.b[o.b.length - 1].x).toBe(1); // 01-05 = 전체 구간 끝
    expect(o.a[0].y).toBe(0);
    expect(o.b[1].y).toBeCloseTo(-0.1, 10);
  });

  it("벤치마크 선은 가진 쪽에서 가져오고 출처를 밝힌다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B)!;
    expect(o.benchmarkFrom).toBe("A");
    expect(o.benchmark).toHaveLength(2);
    expect(o.benchmark[1].y).toBeCloseTo(0.05, 10);
  });

  it("양쪽 다 벤치마크가 없으면 회색 선을 지어내지 않는다", () => {
    const o = buildEquityOverlay(CURVE_B, CURVE_B)!;
    expect(o.benchmarkFrom).toBeNull();
    expect(o.benchmark).toEqual([]);
  });

  it("y 범위는 그려질 선 전체를 덮는다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B)!;
    expect(o.minY).toBeCloseTo(-0.1, 10);
    expect(o.maxY).toBeCloseTo(0.1, 10);
  });

  it("곡선이 없는 런(구버전 기록)끼리는 null — 빈 차트를 그리지 않는다", () => {
    expect(buildEquityOverlay([], [])).toBeNull();
  });

  it("한쪽만 곡선이 있으면 그 한 줄만 그린다", () => {
    const o = buildEquityOverlay(CURVE_A, [])!;
    expect(o.a).toHaveLength(2);
    expect(o.b).toEqual([]);
  });
});

describe("buildEquityOverlay — 신·구 곡선 혼재 차단", () => {
  // v1 런에도 같은 스키마의 equity_curve가 있다(이벤트축 실현 곡선, 청산마다 1점).
  // 키가 같아 그냥 겹쳐지지만, 일별 복리 MTM 곡선과는 **다른 자로 잰 그림**이다.
  it("v1 + v2 혼합이면 레거시 쪽 곡선을 빼고 그 사실을 남긴다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B, {
      aLegacy: true,
      bLegacy: false,
    })!;
    expect(o.excluded).toBe("A");
    expect(o.a).toEqual([]);
    expect(o.b).toHaveLength(2);
  });

  it("빠진 곡선은 y 범위·벤치마크 출처에도 영향을 주지 않는다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B, {
      aLegacy: true,
      bLegacy: false,
    })!;
    expect(o.minY).toBeCloseTo(-0.1, 10);
    expect(o.maxY).toBe(0); // B(0 ~ −0.1)만 반영 — A의 +0.1은 빠진다
    expect(o.benchmarkFrom).toBeNull(); // 벤치마크는 A 곡선에만 있었다
  });

  it("B가 레거시면 B가 빠진다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B, {
      aLegacy: false,
      bLegacy: true,
    })!;
    expect(o.excluded).toBe("B");
    expect(o.b).toEqual([]);
    expect(o.a).toHaveLength(2);
  });

  it("둘 다 v1이면 같은 자라 그대로 겹쳐 그린다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B, {
      aLegacy: true,
      bLegacy: true,
    })!;
    expect(o.excluded).toBeNull();
    expect(o.a).toHaveLength(2);
    expect(o.b).toHaveLength(2);
  });

  it("둘 다 v2면 당연히 그대로 겹쳐 그린다", () => {
    const o = buildEquityOverlay(CURVE_A, CURVE_B)!;
    expect(o.excluded).toBeNull();
    expect(o.a).toHaveLength(2);
    expect(o.b).toHaveLength(2);
  });

  it("혼합인데 v2 쪽에 곡선이 없으면 그릴 게 없다 — null", () => {
    expect(
      buildEquityOverlay(CURVE_A, [], { aLegacy: true, bLegacy: false }),
    ).toBeNull();
  });
});
