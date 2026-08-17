/** 백테스트 지표 뷰 — 수익 / 위험·품질 2그룹 카드 + 자산곡선(벤치마크 병기).
 *
 *  카드 그리드는 섹션 + 카드 컴포넌트 구조라 이후 이슈가 카드만 꽂으면 된다.
 *  각 카드의 title 툴팁이 그 숫자의 정의 한 줄을 들고 있다 — 이름이 거짓말하지
 *  않게 하는 게 이 뷰의 계약 (.scratch/product-benchmark/issues/01 E).
 */

import { useEffect, useRef, type ReactNode } from "react";
import {
  AreaSeries,
  LineSeries,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";

import styles from "./BacktestMetricsView.module.css";
import {
  asAssumptions,
  asBenchmarkMonthlyReturns,
  asDrawdownEvents,
  asEquityCurve,
  asExperiment,
  asMetrics,
  asMonthlyReturns,
  costShareOfTakeProfit,
  experimentLabel,
  formatBasisAssumption,
  formatDrawdownDays,
  formatEntryRule,
  formatNumber,
  formatPct,
  formatPeriod,
  formatPoints,
  formatRatePct,
  formatWon,
  hasBenchmark,
  isLegacyMetrics,
  overfitWarnings,
  roundTripCostPct,
  type Assumptions,
  type DrawdownEvent,
  type EquityPoint,
  type ExperimentStamp,
} from "./backtest-metrics";
import { MonthlyReturnsTable } from "./MonthlyReturnsTable";
import { SortableTh } from "./SortableTh";
import { useTableSort } from "./table-sort";
import { readChartTokens, useResolvedTheme, type ChartTokens } from "./theme";

interface CapitalMetrics {
  initial_capital: number;
  final_capital: number;
  total_pnl: number;
  capital_return: number;
  capital_max_drawdown: number;
}

interface CapitalPoint {
  date: string;
  equity: number;
  drawdown: number;
}

// metrics dict는 initial_capital 설정 시에만 자본금 키를 가진다.
function asCapital(row: Record<string, unknown>): CapitalMetrics | null {
  const m = row.metrics;
  if (
    m &&
    typeof m === "object" &&
    typeof (m as Record<string, unknown>).initial_capital === "number"
  ) {
    return m as unknown as CapitalMetrics;
  }
  return null;
}

function asCapitalCurve(row: Record<string, unknown>): CapitalPoint[] | null {
  const c = row.capital_curve;
  if (Array.isArray(c)) return c as CapitalPoint[];
  return null;
}

function signClass(v: number | null | undefined): string | undefined {
  if (typeof v !== "number" || !Number.isFinite(v)) return undefined;
  return v >= 0 ? styles.cardValuePositive : styles.cardValueNegative;
}

export function BacktestMetricsView({ rows }: { rows: Record<string, unknown>[] }) {
  const metrics = rows.length > 0 ? asMetrics(rows[0]) : null;
  const equityCurve = rows.length > 0 ? asEquityCurve(rows[0]) : [];
  const capital = rows.length > 0 ? asCapital(rows[0]) : null;
  const capitalCurve = rows.length > 0 ? asCapitalCurve(rows[0]) : null;
  if (!metrics) return null;

  const legacy = isLegacyMetrics(metrics);
  const benchmark = hasBenchmark(metrics);
  const basis = metrics.equity_basis;
  const slotBasis = basis === "slot";
  // 슬롯 basis는 슬롯 몫이 초기 자산 고정이라 손익이 재투자되지 않는다 —
  // 누적 수익률·CAGR·칼마가 전부 이 한계를 물려받으므로 같은 단서를 단다.
  const slotCaveat = slotBasis
    ? " · 슬롯 균등 분할 단위 합산 — 손익이 다음 베팅에 재투자되지 않음(비복리). 진짜 복리는 초기 자본금 설정 필요"
    : "";
  const sampleDays = equityCurve.length;
  // 연율화는 표본이 짧을수록 과장된다 (15영업일 런의 +215% 같은 숫자).
  const shortSample = sampleDays > 0 && sampleDays < 60;
  const sampleNote = shortSample
    ? ` · 표본 ${sampleDays}영업일 — 연율화 신뢰 낮음`
    : "";

  const assumptions = asAssumptions(metrics);
  // 자산이 0 이하로 내려간 런의 일별 수익률 표본은 잘려 있다(_daily_returns가
  // 그 구간을 건너뛴다). 그 표본으로 계산한 샤프·소르티노를 소수점까지 보여주면
  // 위 배너("정의되지 않거나 표본이 잘렸다")와 카드가 서로 다른 말을 한다 —
  // CAGR(백엔드 None)과 같이 카드를 비우고, 원값은 툴팁에만 남긴다. 백엔드는
  // 그대로 둔다: 원값은 진단에 쓸 수 있어야 한다(이슈 01 리뷰 N-1).
  const truncated = metrics.equity_depleted === true;
  const truncatedHint = (raw: string) =>
    `표본 절단 — 자산이 0 이하로 내려간 구간이 있어 일별 수익률 표본이 잘렸습니다. 이 표본에서 계산된 원값 ${raw}는 진단용이며 지표로 읽으면 안 됩니다.`;

  // 실험 카운터·경고 배지 (이슈 06 C) — 세어줄 뿐 아무것도 막지 않는다.
  const experiment = asExperiment(metrics);
  const warnings = overfitWarnings(metrics, experiment?.in_sample_repeat);
  const monthly = asMonthlyReturns(metrics);
  const drawdownEvents = asDrawdownEvents(metrics);

  return (
    <div className={styles.wrap}>
      <ExperimentBar experiment={experiment} warnings={warnings} />
      {assumptions && <AssumptionsBanner a={assumptions} basis={basis} />}
      {truncated && (
        <p className={styles.legacyNotice}>
          ⚠️ 슬롯 산술 누적 소진 — 자산곡선이 0 이하로 내려간 구간이 있어 이
          런의 비율 지표(CAGR·샤프·소르티노·칼마)는 정의되지 않거나 표본이
          잘렸습니다. 해당 카드는 비워 두었습니다(원값은 카드에 마우스를
          올리면 보입니다). 누적 수익률·MDD만 읽으세요.
        </p>
      )}
      {legacy && (
        <p className={styles.legacyNotice}>
          ⚠️ 구버전 지표 — 재실행 필요. 이 런의 수익률·MDD·샤프는 청산일에만
          점을 찍는 옛 정의(산술합·실현 기준·기간 미정규화)로 계산됐습니다.
          새 지표(일별 평가 기준)와 섞어 비교하지 마세요. 아래 “—”는 이 런에
          없는 신규 지표입니다.
        </p>
      )}

      <MetricSection title="수익" badge={<BasisBadge basis={basis} />}>
        <MetricCard
          label="누적 수익률"
          value={formatPct(metrics.total_return)}
          valueClass={signClass(metrics.total_return)}
          hint={
            legacy
              ? "구버전 — 거래별 수익률을 슬롯 수로 나눠 산술 합산한 값"
              : `기간 총수익 — 자산곡선 끝/시작 − 1 (일별 평가 기준)${slotCaveat}`
          }
        />
        <MetricCard
          label="CAGR"
          value={truncated ? "—" : formatPct(metrics.cagr)}
          valueClass={truncated ? undefined : signClass(metrics.cagr)}
          hint={
            truncated
              ? truncatedHint(formatPct(metrics.cagr))
              : `연평균 성장률 — 연 252영업일 가정으로 연율화${sampleNote}${slotCaveat}`
          }
        />
        <MetricCard
          label="코스피 대비"
          value={formatPoints(metrics.excess_cagr)}
          valueClass={signClass(metrics.excess_cagr)}
          hint="초과 CAGR — 전략 CAGR − 벤치마크 CAGR (%포인트)"
        />
        <MetricCard
          label="코스피 수익률"
          value={formatPct(metrics.benchmark_return)}
          valueClass={signClass(metrics.benchmark_return)}
          hint="같은 기간 지수 buy&hold 수익률 (지수 조회 실패 시 —)"
        />
      </MetricSection>
      {shortSample && (
        <p className={styles.sampleNote}>
          표본 {sampleDays}영업일 — CAGR·칼마는 연율화라 짧은 기간에서 크게
          부풀 수 있습니다.
        </p>
      )}

      <MetricSection title="위험 · 품질" badge={<BasisBadge basis={basis} />}>
        <MetricCard
          label="MDD"
          value={formatPct(metrics.max_drawdown)}
          valueClass={styles.cardValueNegative}
          hint={
            legacy
              ? "구버전 — 실현 손익만 반영(보유 중 평가손실 미포함)"
              : "최대 낙폭 — 일별 평가 기준, 보유 중 미실현 손실 포함"
          }
        />
        <MetricCard
          label="샤프"
          value={truncated ? "—" : formatNumber(metrics.sharpe_ratio)}
          hint={
            truncated
              ? truncatedHint(formatNumber(metrics.sharpe_ratio))
              : legacy
                ? "구버전 — 거래별 평균/표준편차(기간 정규화·연율화 없음)"
                : "연율화 샤프 — 일별 수익률 기준, 무위험수익률 0 가정"
          }
        />
        <MetricCard
          label="소르티노"
          value={truncated ? "—" : formatNumber(metrics.sortino_ratio)}
          hint={
            truncated
              ? truncatedHint(formatNumber(metrics.sortino_ratio))
              : "연율화 소르티노 — 하방편차 √(Σ min(r,0)²/N)로 나눈 값 (목표수익률 0)"
          }
        />
        <MetricCard
          label="칼마"
          value={truncated ? "—" : formatNumber(metrics.calmar_ratio)}
          hint={
            truncated
              ? truncatedHint(formatNumber(metrics.calmar_ratio))
              : `칼마 — CAGR ÷ |MDD|. 낙폭 한 단위당 수익${sampleNote}${slotCaveat}`
          }
        />
        <MetricCard
          label="손익비(PF)"
          value={formatNumber(metrics.profit_factor)}
          hint="Profit Factor — 이익 거래 순손익 합 ÷ |손실 거래 순손익 합|. 종목별 비중 차이를 무시한 균등 비중 가정(순수익률 합)"
        />
        <MetricCard
          label="승률"
          value={formatPct(metrics.win_rate, 1)}
          hint="순수익(수수료·세금 차감) > 0인 거래 비율"
        />
        <MetricCard
          label="가동률"
          value={formatPct(metrics.exposure, 1)}
          hint="exposure — 일별 (보유 종목 수 ÷ 최대 보유 수)의 평균. 표본은 그날 진입·청산을 모두 처리한 뒤라 진입일은 계상, 청산일은 미계상"
        />
        <MetricCard
          label="거래 수"
          value={metrics.trade_count?.toString() ?? "—"}
          hint="청산까지 완료된 거래 건수"
        />
        <MetricCard
          label="평균 보유일"
          value={formatNumber(metrics.avg_hold_days, 1)}
          hint="진입~청산 영업일 평균"
        />
      </MetricSection>

      {capital ? (
        <MetricSection title="자본금 (₩)">
          <MetricCard
            label="초기 자본금"
            value={formatWon(capital.initial_capital)}
            hint="설정한 시작 현금"
          />
          <MetricCard
            label="기말 자산"
            value={formatWon(capital.final_capital)}
            hint="마지막 청산 후 현금 잔고"
          />
          <MetricCard
            label="총 손익"
            value={formatWon(capital.total_pnl)}
            valueClass={signClass(capital.total_pnl)}
            hint="기말 자산 − 초기 자본금"
          />
          <MetricCard
            label="자본 수익률"
            value={formatPct(capital.capital_return)}
            valueClass={signClass(capital.capital_return)}
            hint="현금계좌 기준 수익률 — 전 거래 청산 후 기말 자산 기준(사이징·현금제약 반영)"
          />
          {/* 자본 basis에선 위 MDD 카드가 같은 곡선의 같은 숫자라 중복 — 숨김 */}
          {basis !== "capital" && (
            <MetricCard
              label="자산 MDD"
              value={formatPct(capital.capital_max_drawdown)}
              valueClass={styles.cardValueNegative}
              hint="현금계좌 일별 평가 기준 최대 낙폭"
            />
          )}
        </MetricSection>
      ) : null}

      <MonthlyReturnsTable
        monthly={monthly}
        benchmark={asBenchmarkMonthlyReturns(metrics)}
      />
      <DrawdownEventsTable events={drawdownEvents} />

      {equityCurve.length > 0 ? (
        <EquityCurveChart points={equityCurve} showBenchmark={benchmark} />
      ) : null}
      {/* 자본 basis면 위 곡선이 곧 이 곡선(같은 리스트) — 척도만 다른 중복이라
          그리지 않는다. v1 기록은 equity_curve가 이벤트축이라 계속 그린다. */}
      {basis !== "capital" && capitalCurve && capitalCurve.length > 0 ? (
        <CapitalCurveChart points={capitalCurve} />
      ) : null}
    </div>
  );
}

/** 실험 카운터 + 과최적화 경고 배지 (.scratch/product-benchmark/issues/06 C).
 *
 *  수십 회의 파라미터 탐색을 **아무도 세어주지 않았고** 그 대부분이 같은
 *  구간에서 이뤄졌다 — "몇 번째 시도였나"가 진짜 발견과 그 구간 과적합을
 *  가르는 정보인데 어디에도 없었다. 여기서 세어준다.
 *
 *  **아무것도 차단하지 않는다** (QuantConnect 파워 게이지 방식). 판단은
 *  사용자 몫이고 도구는 숫자를 세어 옆에 놓을 뿐이다.
 */
function ExperimentBar({
  experiment,
  warnings,
}: {
  experiment: ExperimentStamp | null;
  warnings: ReturnType<typeof overfitWarnings>;
}) {
  const label = experimentLabel(experiment?.index);
  if (!label && warnings.length === 0) return null;
  const period = experiment
    ? formatPeriod(experiment.period_start, experiment.period_end)
    : "—";
  return (
    <div className={styles.experimentBar}>
      {label && (
        <span
          className={styles.experimentBadge}
          title="이 캔버스의 실행 이력에서 센 순번입니다. 같은 구간에서 시도를 거듭할수록 '좋은 결과'가 우연히 나올 확률도 함께 올라갑니다."
        >
          🧪 {label}
        </span>
      )}
      {experiment && period !== "—" && (
        <span className={styles.experimentPeriod} title="이 런의 백테스트 구간">
          {period}
        </span>
      )}
      {warnings.map((w) => (
        <span key={w.id} className={styles.warnBadge} title={w.hint}>
          ⚠ {w.label}
        </span>
      ))}
    </div>
  );
}

/** 드로다운 이벤트 표 (.scratch/product-benchmark/issues/06 B).
 *
 *  MDD 숫자 하나는 "며칠 만에 회복했나"를 말해주지 않는다 — 실제 감내
 *  가능성은 회복 기간이 결정한다. 값은 백엔드가 곡선에서 뽑아 런 이력에
 *  저장한 것을 그대로 읽는다(프론트 재계산 없음 = 이력과 같은 숫자).
 */
function DrawdownEventsTable({ events }: { events: DrawdownEvent[] }) {
  const sort = useTableSort(events);
  if (events.length === 0) return null;
  return (
    <div className={styles.tableBlock}>
      <div className={styles.chartTitle}>
        드로다운 구간
        <span
          className={styles.tableNote}
          title="자산곡선의 고점 → 저점 → 고점 복귀 구간을 깊이 순으로 상위 5개. 지속 영업일은 고점에서 저점까지, 회복 소요일은 저점에서 고점 복귀까지입니다."
        >
          ⓘ 깊이 상위 5개
        </span>
      </div>
      <div className={styles.tableScroll}>
        <table className={styles.eventTable}>
          <thead>
            <tr>
              <SortableTh sort={sort} column="peak_date">
                고점일
              </SortableTh>
              <SortableTh sort={sort} column="trough_date">
                저점일
              </SortableTh>
              <SortableTh sort={sort} column="recovery_date">
                회복일
              </SortableTh>
              <SortableTh sort={sort} column="depth">
                깊이
              </SortableTh>
              <SortableTh sort={sort} column="duration_days">
                지속 영업일
              </SortableTh>
              <SortableTh sort={sort} column="recovery_days">
                회복 소요일
              </SortableTh>
            </tr>
          </thead>
          <tbody>
            {sort.rows.map((e) => (
              <tr key={`${e.peak_date}-${e.trough_date}`}>
                <td>{e.peak_date}</td>
                <td>{e.trough_date}</td>
                <td>{e.recovery_date ?? "미회복"}</td>
                <td className={styles.cardValueNegative}>{formatPct(e.depth)}</td>
                <td>{e.duration_days}일</td>
                <td>{formatDrawdownDays(e.recovery_days)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** 백테스트가 깔고 있는 가정 고지 (.scratch/product-benchmark/issues/03 B).
 *
 *  경고가 아니라 **고지**다 — 이 런이 틀렸다는 신호가 아니라 이 숫자가 어떤
 *  가정 위에 서 있는지 밝히는 상시 각주라 빨간 에러 톤을 쓰지 않는다. 기본은
 *  접힘(요약 한 줄), 값은 전부 `metrics.assumptions`에서 읽는다.
 */
function AssumptionsBanner({
  a,
  basis,
}: {
  a: Assumptions;
  basis?: "capital" | "slot";
}) {
  const roundTrip = roundTripCostPct(a);
  const costShare = costShareOfTakeProfit(a);
  const basisText = formatBasisAssumption(basis);
  const rates = `수수료 ${formatRatePct(a.commission_pct)}×2 · 세금 ${formatRatePct(
    a.tax_pct,
  )} · 슬리피지 ${formatRatePct(a.slippage_pct)}×2`;

  return (
    <details className={styles.assumptions}>
      <summary className={styles.assumptionsSummary}>
        가정: 왕복 비용 <b>{formatPct(roundTrip)}</b> ({rates}) · 체결{" "}
        {formatEntryRule(a)} · 생존편향 있음{" "}
        <span className={styles.assumptionsMark} aria-hidden="true">
          ⓘ
        </span>
      </summary>
      <dl className={styles.assumptionsBody}>
        <dt>거래비용</dt>
        <dd>
          수수료 {formatRatePct(a.commission_pct)} (매수·매도 각 1회) · 세금{" "}
          {formatRatePct(a.tax_pct)} (매도 1회) · 슬리피지{" "}
          {formatRatePct(a.slippage_pct)} (편도, 왕복 2회) → 왕복 합계{" "}
          <b>{formatPct(roundTrip)}</b>.
          {costShare !== null && (
            <>
              {" "}
              익절 목표({formatRatePct(a.take_profit_pct)})의{" "}
              <b>{formatPct(costShare, 1)}</b>가 비용입니다.
            </>
          )}
        </dd>

        <dt>체결 가정</dt>
        <dd>
          {formatEntryRule(a)}. 호가단위 반올림·상하한가·VI(변동성완화장치)·거래정지는
          모델링하지 않습니다 — 실제로는 원하는 가격에 못 사거나 못 팔 수 있습니다.
          거래정지 기간은 그 종목의 시세 결손으로 처리되어 진입은 건너뛰고
          보유는 연장됩니다.
        </dd>

        {/* 유니버스가 현재 스냅샷이라는 것만 코드로 확인된 사실이다(.mst 마스터에는
            거래정지 여부 필드가 없어 정지 종목은 유니버스에 그대로 남는다). 확인
            안 된 항목을 여기 붙이면 배너 전체의 신뢰가 깎인다 — 정지의 실제 영향은
            위 "체결 가정"이 맡는다. */}
        <dt>생존편향</dt>
        <dd>
          유니버스 = KIS <code>.mst</code> 종목 마스터의 <b>현재 상장 종목
          스냅샷</b>입니다. 그 사이 상장폐지된 종목이 빠져 있어 과거 구간
          수익률이 과대 계상될 수 있습니다.
        </dd>

        {basisText && (
          <>
            <dt>지표 기준</dt>
            <dd>{basisText}</dd>
          </>
        )}
      </dl>
    </details>
  );
}

function MetricSection({
  title,
  badge,
  children,
}: {
  title: string;
  badge?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className={styles.section}>
      <div className={styles.sectionTitle}>
        {title}
        {badge}
      </div>
      <div className={styles.cardGrid}>{children}</div>
    </section>
  );
}

/** 이 섹션 숫자들이 어느 곡선에서 나왔는지 — 슬롯(비복리) vs 현금계좌. */
function BasisBadge({ basis }: { basis?: "capital" | "slot" }) {
  if (!basis) return null;
  const capital = basis === "capital";
  return (
    <span
      className={styles.basisBadge}
      title={
        capital
          ? "현금계좌 MTM — 주수·현금·차단기가 반영된 실제 계좌 평가. 손익이 다음 매수 규모에 재투자됩니다(복리). 보유분은 매도 비용을 미리 빼지 않은 평가액입니다."
          : "슬롯 균등 분할 MTM — 슬롯 몫이 초기 자산의 1/최대보유수로 고정이라 손익이 재투자되지 않습니다(비복리). 미실현분도 왕복 비용(수수료·세금·매도 슬리피지)을 반영해 확정분과 같은 자로 잽니다. 복리 곡선은 초기 자본금을 설정하세요."
      }
    >
      평가 기준: {capital ? "현금계좌" : "슬롯(비복리)"}
    </span>
  );
}

function MetricCard({
  label,
  value,
  valueClass,
  hint,
}: {
  label: string;
  value: string;
  valueClass?: string;
  hint?: string;
}) {
  return (
    <div className={styles.card} title={hint}>
      <div className={styles.cardLabel}>{label}</div>
      <div className={`${styles.cardValue} ${valueClass ?? ""}`}>{value}</div>
    </div>
  );
}

function dateToTime(d: string): UTCTimestamp {
  return (new Date(d + "T00:00:00Z").getTime() / 1000) as UTCTimestamp;
}

/**
 * lightweight-charts는 time 오름차순·유니크를 강제하며 위반 시 동기 throw한다.
 * 백엔드가 날짜당 1포인트를 보장하지만, 잘못된 날짜(NaN time)나 비정렬·중복이
 * 들어와도 차트가(나아가 앱 전체가) 죽지 않도록 방어한다.
 */
function toChartSeries<T extends { date: string }>(
  points: T[],
  value: (p: T) => number,
): { time: UTCTimestamp; value: number }[] {
  const byTime = new Map<number, number>();
  for (const p of points) {
    const t = dateToTime(p.date);
    if (!Number.isFinite(t)) continue;
    const v = value(p);
    if (!Number.isFinite(v)) continue;
    byTime.set(t as number, v); // 같은 time이면 마지막 값 유지
  }
  return [...byTime.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([t, v]) => ({ time: t as UTCTimestamp, value: v }));
}

/** 벤치마크를 전략과 같은 자(누적 수익률 %)로 환산 — equity[0] 기준 정규화값. */
function benchmarkCumulative(points: EquityPoint[]): (p: EquityPoint) => number {
  const base = points[0]?.benchmark_equity;
  return (p) =>
    typeof base === "number" && base > 0 && typeof p.benchmark_equity === "number"
      ? (p.benchmark_equity / base - 1) * 100
      : Number.NaN;
}

/** 차트 레벨(배경·그리드·축) 옵션 — 생성과 테마 갱신이 같은 값을 쓰도록 한 곳에서. */
function chartLayoutOptions(c: ChartTokens) {
  return {
    layout: { background: { color: c.background }, textColor: c.text },
    grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
    rightPriceScale: { borderColor: c.border },
    timeScale: { borderColor: c.border, timeVisible: false },
  };
}

function EquityCurveChart({
  points,
  showBenchmark,
}: {
  points: EquityPoint[];
  showBenchmark: boolean;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  // lightweight-charts는 CSS를 모른다 — 토큰을 읽어 옵션으로 넘긴다.
  // 이 차트는 **점별 색이 없어서** 테마 변경을 applyOptions로 처리한다.
  // 다시 만들면 사용자의 줌·팬이 날아간다.
  const seriesRef = useRef<ISeriesApi<"Line" | "Area">[]>([]);
  const theme = useResolvedTheme();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const c = readChartTokens();
    const chart = createChart(container, {
      autoSize: true,
      ...chartLayoutOptions(c),
    });
    chartRef.current = chart;

    const cumLine = chart.addSeries(LineSeries, {
      color: c.down,
      lineWidth: 2,
      title: "전략",
      priceFormat: { type: "percent" },
    });
    cumLine.setData(toChartSeries(points, (p) => p.cumulative_return * 100));

    let benchRef: ISeriesApi<"Line"> | null = null;
    if (showBenchmark) {
      const benchLine = chart.addSeries(LineSeries, {
        color: c.benchmark,
        lineWidth: 1,
        title: "코스피",
        priceFormat: { type: "percent" },
      });
      benchLine.setData(toChartSeries(points, benchmarkCumulative(points)));
      benchRef = benchLine;
    }

    const ddArea = chart.addSeries(
      AreaSeries,
      {
        topColor: c.drawdownTop,
        bottomColor: c.drawdownBottom,
        lineColor: c.drawdownLine,
        lineWidth: 1,
        title: "Drawdown",
        priceFormat: { type: "percent" },
      },
      1,
    );
    ddArea.setData(toChartSeries(points, (p) => p.drawdown * 100));
    seriesRef.current = benchRef ? [cumLine, ddArea, benchRef] : [cumLine, ddArea];

    chart.timeScale().fitContent();

    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = [];
    };
  }, [points, showBenchmark]);

  // 테마 변경 — 줌·팬을 유지한 채 색만 갈아 끼운다.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const c = readChartTokens();
    chart.applyOptions(chartLayoutOptions(c));
    const [cumLine, ddArea, benchLine] = seriesRef.current;
    cumLine?.applyOptions({ color: c.down });
    benchLine?.applyOptions({ color: c.benchmark });
    ddArea?.applyOptions({
      topColor: c.drawdownTop,
      bottomColor: c.drawdownBottom,
      lineColor: c.drawdownLine,
    });
  }, [theme]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartTitle}>자산 곡선 (일별 평가, 누적 %)</div>
      <div className={styles.legend}>
        <span className={styles.legendItem}>
          <span
            className={styles.legendSwatch}
            style={{ background: "var(--down)" }}
          />
          전략
        </span>
        {showBenchmark && (
          <span className={styles.legendItem}>
            <span
              className={styles.legendSwatch}
              style={{ background: "var(--chart-benchmark)" }}
            />
            코스피 (buy&hold)
          </span>
        )}
        <span className={styles.legendItem}>
          <span
            className={styles.legendSwatch}
            style={{ background: "var(--chart-dd-line)" }}
          />
          Drawdown
        </span>
      </div>
      <div ref={containerRef} className={styles.chart} />
    </div>
  );
}

function CapitalCurveChart({ points }: { points: CapitalPoint[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Line" | "Area">[]>([]);
  const theme = useResolvedTheme();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const c = readChartTokens();
    const chart = createChart(container, {
      autoSize: true,
      ...chartLayoutOptions(c),
    });
    chartRef.current = chart;

    const equityLine = chart.addSeries(LineSeries, {
      color: c.equity,
      lineWidth: 2,
      title: "자산(₩)",
    });
    equityLine.setData(toChartSeries(points, (p) => p.equity));

    const ddArea = chart.addSeries(
      AreaSeries,
      {
        topColor: c.drawdownTop,
        bottomColor: c.drawdownBottom,
        lineColor: c.drawdownLine,
        lineWidth: 1,
        title: "Drawdown",
        priceFormat: { type: "percent" },
      },
      1,
    );
    ddArea.setData(toChartSeries(points, (p) => p.drawdown * 100));
    seriesRef.current = [equityLine, ddArea];

    chart.timeScale().fitContent();
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = [];
    };
  }, [points]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const c = readChartTokens();
    chart.applyOptions(chartLayoutOptions(c));
    const [equityLine, ddArea] = seriesRef.current;
    equityLine?.applyOptions({ color: c.equity });
    ddArea?.applyOptions({
      topColor: c.drawdownTop,
      bottomColor: c.drawdownBottom,
      lineColor: c.drawdownLine,
    });
  }, [theme]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartTitle}>자산 곡선 (₩, 일별 평가)</div>
      <div ref={containerRef} className={styles.chart} />
    </div>
  );
}
