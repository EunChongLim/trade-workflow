/** 실행 결과 sessionStorage 캐시의 경량화 규칙 (이슈 05 리뷰).
 *
 *  왜 따로 있나: 이 규칙은 **백엔드와 맞물린 계약**이고 틀렸을 때 조용히 깨진다.
 *  너무 적게 지우면 쿼터를 넘겨 캐시가 통째로 버려지고("새로고침하면 결과가
 *  사라진다"는 원인 불명 버그), 너무 많이 지우면 새로고침 후 지표·진단 화면이
 *  빈다. 둘 다 예외도 경고도 없이 일어난다 — 그래서 테스트로 못 박는다.
 */

import type { PipelineResult } from "./types";

/** 행마다 값이 **다른** 무거운 컬럼 — 한 행만 남겨도 쓸모가 없어 전부 버린다.
 *  (새로고침 후 캔들 차트는 재실행 필요 — 이슈 05 이전부터의 동작) */
export const STORAGE_EXCLUDED_COLUMNS = new Set(["ohlcv"]);

/** 모든 행에 **똑같이 복제되는** 무거운 컬럼 — 백엔드 ``run_history._STRIP``과
 *  같은 목록(backend/src/swing_trader/run_history.py).
 *
 *  백엔드는 요약 top-level에 따로 보관하므로 행에서 전부 지운다. 프론트에는
 *  그런 자리가 없고 이 값들을 읽는 곳이 전부 ``rows[0]``이다
 *  (BacktestMetricsView·DiagnosticsView). 그래서 **0번 행만 남기고** 나머지
 *  복제본을 버린다 — 크기는 행 수만큼 줄고 화면은 그대로 산다.
 *
 *  이게 중요해진 이유: equity_curve가 거래당 → **영업일당**으로 늘었고 metrics에
 *  월별 수익률·드로다운 구간이 들어왔다. 다년 런에서 이 덩어리가 행 수만큼
 *  복제되면 sessionStorage 쿼터를 넘긴다. */
export const STORAGE_DUPLICATED_COLUMNS = new Set([
  "metrics",
  "diagnostics",
  "equity_curve",
  "capital_curve",
  "daily_node_counts",
]);

export function stripHeavyColumns(result: PipelineResult): PipelineResult {
  const lightened: Record<string, Record<string, unknown>[]> = {};
  for (const [nodeId, rows] of Object.entries(result.node_results)) {
    lightened[nodeId] = rows.map((row, i) => {
      const next: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(row)) {
        if (STORAGE_EXCLUDED_COLUMNS.has(k)) continue;
        if (i > 0 && STORAGE_DUPLICATED_COLUMNS.has(k)) continue;
        next[k] = v;
      }
      return next;
    });
  }
  return {
    node_results: lightened,
    terminal_node_ids: result.terminal_node_ids,
  };
}
