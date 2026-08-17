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
  type FunnelStage,
  type FunnelSummary,
  type FunnelUnit,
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

/** 관심종목 크기(일평균)는 건수 규모와 다른 자를 쓰므로 막대도 구분한다. */
function barClass(unit: FunnelUnit, hasConversion: boolean): string {
  if (unit === "daily_avg") return `${styles.bar} ${styles.barLevel}`;
  return hasConversion ? `${styles.bar} ${styles.barStrong}` : styles.bar;
}

/** 각 단계가 **무엇을 몇 번 센 값인지** — 단위 태그(라벨 옆 작은 글씨). */
const UNIT_TAGS: Record<FunnelUnit, string> = {
  batch_sum: "발굴 배치 합",
  daily_avg: "일평균",
  daily_events: "영업일 누적",
  count: "체결 건수",
};

/** 단위별 계수 규칙 — 막대·값에 붙는 툴팁(오독 방지의 마지막 설명). */
const UNIT_HINTS: Record<FunnelUnit, string> = {
  batch_sum: "발굴 주기(방문일)마다 그날 통과한 종목 수를 더한 값",
  daily_avg: "영업일마다 잰 관심종목 개수의 평균",
  daily_events:
    "영업일마다 관심종목 전체를 다시 평가한 횟수의 합 — 같은 종목이 남아 있는 날마다 다시 세어진다",
  count: "실제로 체결된 거래 수",
};

/** 전환율을 못 붙이는 단계의 오른쪽 열 — 비율 대신 **집계 주기**를 밝힌다
 *  (라벨 옆 단위 태그가 "무엇을", 이 자리가 "언제마다"를 맡는다). */
const UNIT_PERIODS: Record<FunnelUnit, string> = {
  batch_sum: "발굴 주기마다 집계",
  daily_avg: "영업일마다 집계",
  daily_events: "영업일마다 재집계",
  count: "기간 전체 합",
};

function levelNote(stage: FunnelStage, funnel: FunnelSummary): string {
  if (stage.unit === "daily_avg") {
    return funnel.watchlistMaxSize === null
      ? `일평균 ${fmtCount(stage.value)}`
      : `일평균 ${fmtCount(stage.value)} · 최대 ${fmtCount(funnel.watchlistMaxSize)}`;
  }
  return UNIT_PERIODS[stage.unit];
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
  // 막대 길이는 "그 층이 처리한 건수 규모"일 뿐 층 간 비율이 아니다.
  // 관심종목(일평균)만 자가 다르므로 축을 분리한다 — 건수 축에 얹으면
  // 1030 옆의 21.9가 2%로 뭉개져 "0에 가깝다"고 오독된다.
  const countMax = Math.max(
    ...funnel.stages.filter((s) => s.unit !== "daily_avg").map((s) => s.value),
    0,
  );
  const levelMax = Math.max(
    funnel.watchlistMaxSize ?? 0,
    ...funnel.stages.filter((s) => s.unit === "daily_avg").map((s) => s.value),
    0,
  );
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        층별 통과량 (발굴 → 진입)
        <span className={styles.headerNote}>
          비교 가능한 전환율: 타점 → 진입
        </span>
      </summary>
      <div className={styles.blockBody}>
        <div className={styles.funnel}>
          {funnel.stages.map((stage) => {
            const isLevel = stage.unit === "daily_avg";
            return (
              <div key={stage.key} className={styles.funnelRow}>
                <span className={styles.funnelLabel} title={UNIT_HINTS[stage.unit]}>
                  {stage.label}
                  <span className={styles.unitTag}> {UNIT_TAGS[stage.unit]}</span>
                </span>
                <div className={styles.track} title={UNIT_HINTS[stage.unit]}>
                  <div
                    className={barClass(stage.unit, stage.conversion !== null)}
                    style={{
                      width: barWidth(stage.value, isLevel ? levelMax : countMax),
                    }}
                  />
                </div>
                <span className={styles.funnelValue}>
                  {fmtCount(stage.value)}
                </span>
                <span className={styles.conversion}>
                  {stage.conversion !== null
                    ? `${stage.conversionFrom} 대비 ${fmtPct(stage.conversion, false)}`
                    : levelNote(stage, funnel)}
                </span>
              </div>
            );
          })}
        </div>
        <p className={styles.note}>
          이 블록은 깔때기가 아니라 <strong>층별 작업량 계측</strong>이다 —
          발굴은 발굴 주기마다, 타점은 영업일마다 관심종목 전체를 다시 세므로
          층끼리 나눠 "몇 % 남았다"로 읽으면 안 된다(같은 종목이 여러 번
          계수된다). 비율을 낼 수 있는 유일한 쌍은{" "}
          <strong>타점 통과 → 진입</strong>이다 — 같은 날 같은 후보에서 슬롯만큼
          고른 결과라 부분집합이 보장된다. 막대 길이도 각 층의 건수 규모일 뿐,
          층 간 비율이 아니다.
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
