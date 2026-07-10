import { describe, expect, it } from "vitest";

import { tradeTableColumns } from "./run-detail";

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
