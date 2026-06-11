import { describe, expect, it } from "vitest";
import { EMPTY_SLOT, slotKey } from "./trade-monitor-state";

describe("trade monitor 슬롯", () => {
  it("slotKey가 캔버스 키별 IndexedDB 키를 만든다", () => {
    expect(slotKey("user/gc")).toBe("tradeMonitorState:user/gc");
    expect(slotKey("draft")).toBe("tradeMonitorState:draft");
  });

  it("EMPTY_SLOT 모양", () => {
    expect(EMPTY_SLOT).toEqual({
      partialTrades: {},
      dailyNodeCounts: {},
      lastRunAt: null,
    });
  });
});
