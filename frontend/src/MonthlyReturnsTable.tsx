/** 월별·연도별 수익률 표 (.scratch/product-benchmark/issues/06 A).
 *
 *  "2023·24는 좋고 2022는 나빴다"를 손으로 별도 런을 돌려 확인하던 것을,
 *  장기 런 한 번으로 드러내는 표. 더 중요한 건 과최적화 탐지 — **수익이 몇
 *  달에 몰려 있으면 우연일 확률이 높다**는 신호는 이 표에서만 보인다.
 *
 *  히트맵 이미지가 아니라 **숫자를 읽는 표**다. 색은 눈이 몰림을 먼저 잡게
 *  거들 뿐이라 값은 항상 셀 안에 그대로 찍는다.
 */

import { Fragment, type CSSProperties } from "react";

import {
  MONTH_KEYS,
  formatPct,
  monthlyYearRows,
  type MonthlyReturns,
} from "./backtest-metrics";
import styles from "./MonthlyReturnsTable.module.css";

// ── 색 ────────────────────────────────────────────────────────────────────
// 셀 배경만은 CSS로 못 쓴다 — 값 크기에 비례해 **알파를 계산**해야 하기 때문.
// 그래서 색 자체는 토큰이 소유하고(tokens.css의 --up-rgb/--down-rgb는 알파를
// 씌울 수 있게 "r, g, b" 성분만 담는다) 여기서는 알파만 정한다.
// 방향은 이 저장소 관례를 따른다 (StockDetailCardView: 양수 빨강 / 음수 파랑).
const POSITIVE_RGB_VAR = "var(--up-rgb)";
const NEGATIVE_RGB_VAR = "var(--down-rgb)";
// 이 크기(±10%)에서 농도가 최대 — 그 이상은 더 진해지지 않는다(대비 확보).
const FULL_SCALE = 0.1;
const MAX_ALPHA = 0.45;

/** 값 크기에 비례한 배경 농도. 0 부근은 거의 무색이라 "무변동"이 눈에 안 띈다. */
function heatStyle(value: number): CSSProperties {
  if (!Number.isFinite(value) || value === 0) return {};
  const alpha = Math.min(Math.abs(value) / FULL_SCALE, 1) * MAX_ALPHA;
  const rgb = value > 0 ? POSITIVE_RGB_VAR : NEGATIVE_RGB_VAR;
  return { background: `rgba(${rgb}, ${alpha.toFixed(3)})` };
}

export function MonthlyReturnsTable({
  monthly,
  benchmark,
}: {
  monthly: MonthlyReturns | null | undefined;
  /** 있으면 각 연도 행 아래에 회색 병기 행 (이슈 01의 benchmark_equity 계열). */
  benchmark?: MonthlyReturns | null;
}) {
  const rows = monthlyYearRows(monthly, benchmark);
  if (rows.length === 0) return null;

  return (
    <div className={styles.wrap}>
      <div className={styles.title}>
        월별 수익률
        <span
          className={styles.note}
          title="월 수익률 = 그 달 마지막 평가액 ÷ 직전 달 마지막 평가액 − 1. 연간은 월들의 합이 아니라 복리(연말/연초)입니다. 백테스트 구간 밖의 달도 0.0%로 채워 열을 맞췄으니 구간과 함께 읽으세요."
        >
          ⓘ 월말 평가액 기준 · 연간은 복리
        </span>
      </div>
      <div className={styles.scroll}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.yearHead}>연도</th>
              {MONTH_KEYS.map((m) => (
                <th key={m} className={styles.monthHead}>
                  {Number(m)}
                </th>
              ))}
              <th className={styles.ytdHead}>연간</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <Fragment key={row.year}>
                <tr>
                  <th scope="row" className={styles.yearCell}>
                    {row.year}
                  </th>
                  {row.months.map((v, i) => (
                    <td
                      key={MONTH_KEYS[i]}
                      className={styles.cell}
                      style={{ ...heatStyle(v), color: "var(--text)" }}
                    >
                      {formatPct(v, 1)}
                    </td>
                  ))}
                  <td
                    className={styles.ytdCell}
                    style={{ ...heatStyle(row.ytd), color: "var(--text)" }}
                  >
                    {formatPct(row.ytd, 1)}
                  </td>
                </tr>
                {row.benchmarkMonths && (
                  <tr className={styles.benchRow}>
                    <th scope="row" className={styles.benchLabel}>
                      코스피
                    </th>
                    {row.benchmarkMonths.map((v, i) => (
                      <td
                        key={MONTH_KEYS[i]}
                        className={styles.cell}
                        style={{ color: "var(--text-muted)" }}
                      >
                        {formatPct(v, 1)}
                      </td>
                    ))}
                    <td className={styles.ytdCell} style={{ color: "var(--text-muted)" }}>
                      {formatPct(row.benchmarkYtd, 1)}
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
