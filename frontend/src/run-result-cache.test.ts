import { describe, expect, it } from "vitest";

import {
  STORAGE_DUPLICATED_COLUMNS,
  stripHeavyColumns,
} from "./run-result-cache";
import type { PipelineResult } from "./types";

/** metrics/equity_curve가 **모든 행에 복제된** 백엔드 응답 모양. */
function result(rowCount: number): PipelineResult {
  const metrics = { cagr: 0.09, monthly_returns: { "2024": { "01": 0.1 } } };
  const equity = Array.from({ length: 300 }, (_, i) => ({ date: `d${i}`, equity: i }));
  return {
    node_results: {
      trade: Array.from({ length: rowCount }, (_, i) => ({
        ticker: `00593${i}`,
        profit: i,
        metrics,
        diagnostics: { exits: {} },
        equity_curve: equity,
        capital_curve: equity,
        daily_node_counts: [{ date: "d0", items: [] }],
        ohlcv: [{ date: "d0", close: 1 }],
      })),
    },
    terminal_node_ids: ["trade"],
  } as unknown as PipelineResult;
}

describe("stripHeavyColumns — sessionStorage 캐시 경량화", () => {
  it("0번 행은 지표·진단을 그대로 들고 있다 (읽는 쪽이 전부 rows[0])", () => {
    const rows = stripHeavyColumns(result(5)).node_results.trade;
    for (const key of STORAGE_DUPLICATED_COLUMNS) {
      expect(rows[0][key], `rows[0].${key}가 사라졌다`).toBeDefined();
    }
  });

  it("1번 행부터는 복제본을 버린다 (여기가 쿼터를 넘기던 원인)", () => {
    const rows = stripHeavyColumns(result(5)).node_results.trade;
    for (const row of rows.slice(1)) {
      for (const key of STORAGE_DUPLICATED_COLUMNS) {
        expect(row[key], `${key} 복제본이 남았다`).toBeUndefined();
      }
    }
  });

  it("행마다 다른 일반 컬럼은 모든 행에서 살아남는다", () => {
    const rows = stripHeavyColumns(result(3)).node_results.trade;
    expect(rows.map((r) => r.ticker)).toEqual(["005930", "005931", "005932"]);
    expect(rows.map((r) => r.profit)).toEqual([0, 1, 2]);
  });

  it("ohlcv는 0번 행에서도 버린다 — 행마다 값이 달라 한 행만 남겨도 못 쓴다", () => {
    const rows = stripHeavyColumns(result(3)).node_results.trade;
    for (const row of rows) expect(row.ohlcv).toBeUndefined();
  });

  it("직렬화 크기가 행 수에 비례해 늘지 않는다", () => {
    const small = JSON.stringify(stripHeavyColumns(result(2))).length;
    const large = JSON.stringify(stripHeavyColumns(result(60))).length;
    // 무거운 덩어리가 한 번만 실리므로 행 30배에도 크기는 몇 배 수준에 그친다.
    // (경량화 전에는 거의 30배가 됐다 — 그게 쿼터 초과의 원인)
    expect(large).toBeLessThan(small * 3);
  });

  it("행이 없는 노드도 그대로 통과한다", () => {
    const empty = { node_results: { a: [] }, terminal_node_ids: ["a"] } as unknown as PipelineResult;
    expect(stripHeavyColumns(empty)).toEqual(empty);
  });

  it("백엔드 _STRIP과 같은 목록을 든다 (backend/src/swing_trader/run_history.py)", () => {
    // 백엔드가 목록을 늘리면 여기도 늘어야 한다 — 손으로 옮긴 사본이라
    // 자동 동기는 안 되지만, 최소한 무엇을 베꼈는지 명시해 둔다.
    expect([...STORAGE_DUPLICATED_COLUMNS].sort()).toEqual([
      "capital_curve",
      "daily_node_counts",
      "diagnostics",
      "equity_curve",
      "metrics",
    ]);
  });
});
