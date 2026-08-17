/** 백테스트 진단 전용 뷰 (.scratch/product-benchmark/issues/04 B).
 *
 *  퍼널 / 청산 사유 분포 / 손익비 / 분기별 — 백엔드가 이미 산출한
 *  `diagnostics`를 **렌더만** 한다 (신규 계산 없음, 파싱은 diagnostics.ts).
 *  블록별로 필드가 없으면 그 블록만 조용히 생략한다.
 */

import { useMemo } from "react";

import {
  parseDiagnostics,
  type ExitSummary,
  type FunnelSummary,
  type PayoffSummary,
  type QuarterRow,
} from "./diagnostics";
import styles from "./DiagnosticsView.module.css";

/** 소수 비율(0.0483) → "+4.83%". 등락 색은 signClass가 따로 맡는다. */
function fmtPct(value: number, withSign = true): string {
  const sign = withSign && value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(2)}%`;
}

function fmtCount(value: number): string {
  return Number.isInteger(value)
    ? value.toLocaleString()
    : value.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

/** 등락 색 관례 = StockDetailCardView와 동일 (양수 빨강 / 음수 파랑). */
function signClass(value: number): string {
  if (value > 0) return styles.up;
  if (value < 0) return styles.down;
  return "";
}

function barWidth(value: number, max: number): string {
  if (max <= 0 || value <= 0) return "0%";
  // 아주 작은 단계도 존재는 보이게 — 최소 2%.
  return `${Math.max(2, (value / max) * 100).toFixed(1)}%`;
}

export function DiagnosticsView({ rows }: { rows: Record<string, unknown>[] }) {
  const summary = useMemo(
    () => parseDiagnostics(rows.length > 0 ? rows[0].diagnostics : null),
    [rows],
  );
  if (summary === null) return null;

  return (
    <div className={styles.wrap}>
      {summary.funnel && <FunnelBlock funnel={summary.funnel} />}
      {summary.exits && <ExitBlock exits={summary.exits} />}
      {summary.payoff && <PayoffBlock payoff={summary.payoff} />}
      {summary.quarters.length > 0 && (
        <QuarterBlock quarters={summary.quarters} />
      )}
    </div>
  );
}

function FunnelBlock({ funnel }: { funnel: FunnelSummary }) {
  const max = Math.max(...funnel.stages.map((s) => s.value), 0);
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        발굴 → 진입 퍼널
        {funnel.watchlistMaxSize !== null && (
          <span className={styles.headerNote}>
            관심종목 최대 {fmtCount(funnel.watchlistMaxSize)}종목
          </span>
        )}
      </summary>
      <div className={styles.blockBody}>
        <div className={styles.funnel}>
          {funnel.stages.map((stage, i) => (
            <div key={stage.key} className={styles.funnelRow}>
              <span className={styles.funnelLabel}>{stage.label}</span>
              <div className={styles.track}>
                <div
                  className={
                    i === funnel.stages.length - 1
                      ? `${styles.bar} ${styles.barStrong}`
                      : styles.bar
                  }
                  style={{ width: barWidth(stage.value, max) }}
                />
              </div>
              <span className={styles.funnelValue}>{fmtCount(stage.value)}</span>
              <span className={styles.conversion}>
                {stage.conversion === null
                  ? ""
                  : `→ ${fmtPct(stage.conversion, false)}`}
              </span>
            </div>
          ))}
        </div>
        <p className={styles.note}>
          전환율은 직전 단계 대비. 발굴·타점 통과는 기간 합(연인원), 관심종목은
          일평균이라 단계별 단위가 다르다.
        </p>
        {funnel.slotBlockedDays !== null && funnel.slotBlockedDays > 0 && (
          <p className={styles.warn}>
            ⚠ 슬롯 부족으로 진입 못한 날 {fmtCount(funnel.slotBlockedDays)}일 —
            재고를 안 팔면서 신규 발주가 대기했다는 뜻이다.
          </p>
        )}
      </div>
    </details>
  );
}

function ExitBlock({ exits }: { exits: ExitSummary }) {
  const max = Math.max(...exits.rows.map((r) => r.count), 0);
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        청산 사유 분포
        <span className={styles.headerNote}>
          손절:익절 {exits.stopLossCount}:{exits.takeProfitCount} · 총{" "}
          {fmtCount(exits.total)}건
        </span>
      </summary>
      <div className={styles.blockBody}>
        {exits.rows.map((row) => (
          <div key={row.reason} className={styles.exitRow}>
            <span className={styles.exitLabel} title={row.reason}>
              {row.label}
            </span>
            <div className={styles.track}>
              <div
                className={styles.bar}
                style={{ width: barWidth(row.count, max) }}
              />
            </div>
            <span className={styles.exitCount}>{fmtCount(row.count)}건</span>
            <span className={`${styles.exitReturn} ${signClass(row.avgReturn)}`}>
              {fmtPct(row.avgReturn)}
            </span>
          </div>
        ))}
      </div>
    </details>
  );
}

function PayoffBlock({ payoff }: { payoff: PayoffSummary }) {
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        손익비
        <span className={styles.headerNote}>
          승 {payoff.winCount} · 패 {payoff.lossCount}
        </span>
      </summary>
      <div className={styles.blockBody}>
        <div className={styles.payoff}>
          <div className={styles.payoffCell}>
            <span className={styles.payoffLabel}>평균 이익</span>
            <span className={`${styles.payoffValue} ${signClass(payoff.avgWinPct)}`}>
              {fmtPct(payoff.avgWinPct)}
            </span>
          </div>
          <div className={styles.payoffCell}>
            <span className={styles.payoffLabel}>평균 손실</span>
            <span
              className={`${styles.payoffValue} ${signClass(payoff.avgLossPct)}`}
            >
              {fmtPct(payoff.avgLossPct)}
            </span>
          </div>
          <div className={styles.payoffCell}>
            <span className={styles.payoffLabel}>손익비 (평균이익÷|평균손실|)</span>
            <span className={styles.payoffValue}>
              {payoff.payoffRatio.toFixed(2)}
            </span>
          </div>
          <div className={styles.payoffCell}>
            <span className={styles.payoffLabel}>승 / 패 건수</span>
            <span className={styles.payoffValue}>
              {payoff.winCount} / {payoff.lossCount}
            </span>
          </div>
        </div>
      </div>
    </details>
  );
}

function QuarterBlock({ quarters }: { quarters: QuarterRow[] }) {
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        분기별
        <span className={styles.headerNote}>{quarters.length}개 분기</span>
      </summary>
      <div className={styles.blockBody}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th>분기</th>
              <th className={styles.num}>거래수</th>
              <th className={styles.num}>평균수익률</th>
            </tr>
          </thead>
          <tbody>
            {quarters.map((q) => (
              <tr key={q.quarter}>
                <td>{q.quarter}</td>
                <td className={styles.num}>{fmtCount(q.tradeCount)}</td>
                <td className={`${styles.num} ${signClass(q.avgReturn)}`}>
                  {fmtPct(q.avgReturn)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
