/** 이력·모니터 통합 모달의 순수 로직 (.scratch/history-monitor-merge/issues/02). */

import type { TradeRow } from "./types";

/** 라이브 partialTrades(노드별 누적)를 append 순서 유지로 결합. */
export function flattenPartialTrades(
  partialTrades: Record<string, TradeRow[]>,
): { nodeId: string; row: TradeRow }[] {
  const out: { nodeId: string; row: TradeRow }[] = [];
  for (const [nodeId, rows] of Object.entries(partialTrades)) {
    for (const row of rows) {
      out.push({ nodeId, row });
    }
  }
  return out;
}

/** 과거 런 거래 테이블의 컬럼 목록을 도출한다.

 *  백테스트 거래 dict는 노드 구성에 따라 컬럼이 달라서(동적 DataFrame)
 *  첫 행들의 key 합집합을 등장 순서대로 쓰되, 객체/배열 값 컬럼(중첩 구조)은
 *  표에 못 그리므로 제외한다.
 */
export function tradeTableColumns(
  rows: Array<Record<string, unknown>>,
  sample: number = 20,
): string[] {
  const cols: string[] = [];
  const seen = new Set<string>();
  for (const row of rows.slice(0, sample)) {
    for (const [k, v] of Object.entries(row)) {
      if (seen.has(k)) continue;
      seen.add(k);
      if (v !== null && typeof v === "object") continue; // 중첩 구조 제외
      cols.push(k);
    }
  }
  return cols;
}
