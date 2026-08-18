/** Trade Monitor 캔버스별 슬롯 — IndexedDB 키 `tradeMonitorState:{캔버스 키}`.
 *  (스펙 2026-06-12 §3 — 캔버스 전환 시 그 캔버스의 마지막 실행 데이터만 표시) */

import { idbGet, idbPut } from "./idb";
import { scopedKey } from "./user-scope";
import type { DailyNodeCountsEntry, TradeRow } from "./types";

export interface TradeMonitorSlot {
  partialTrades: Record<string, TradeRow[]>;
  dailyNodeCounts: Record<string, DailyNodeCountsEntry[]>;
  /** 이 캔버스의 마지막 실행 완료 시각 (ISO). 실행 전 null. */
  lastRunAt: string | null;
}

export const EMPTY_SLOT: TradeMonitorSlot = {
  partialTrades: {},
  dailyNodeCounts: {},
  lastRunAt: null,
};

/** 슬롯 키 — 캔버스 축 위에 **사용자 축**을 얹는다 (이슈 14 E항).
 *  `tradeMonitorState:{캔버스}::{사용자}` — 같은 브라우저에서 계정을 바꿔도
 *  이전 사용자의 거래 모니터 데이터가 보이지 않는다. */
export function slotKey(wsKey: string): string {
  return scopedKey(`tradeMonitorState:${wsKey}`);
}

export async function loadSlot(wsKey: string): Promise<TradeMonitorSlot> {
  const v = await idbGet<TradeMonitorSlot>(slotKey(wsKey));
  if (!v) return EMPTY_SLOT;
  return {
    partialTrades: v.partialTrades ?? {},
    dailyNodeCounts: v.dailyNodeCounts ?? {},
    lastRunAt: v.lastRunAt ?? null,
  };
}

export function persistSlot(wsKey: string, slot: TradeMonitorSlot): void {
  void idbPut(slotKey(wsKey), slot); // 실패는 idbPut 내부 silent
}
