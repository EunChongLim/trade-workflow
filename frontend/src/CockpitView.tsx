/** 오늘의 상황판 — **첫 화면** (PRD S2).
 *
 *  ## 이 화면이 지키는 것
 *
 *  1. **"조회 실패"와 "없음"은 다른 말이다.** 섹션마다 자기 상태를 갖고
 *     (`cockpit.ts`의 `SectionState`), 실패한 섹션은 **숨지 않고** 공용
 *     `LoadFailure`로 실패를 말한다. 한 섹션의 실패가 다른 섹션을 가리지
 *     않는다 — 감사 F-5·F-12·F-13이 전부 이 구분이 없어서 생긴 결함이었다.
 *  2. **KIS는 자동으로 부르지 않는다.** 화면을 열 때 읽는 것은 저장된
 *     스냅샷(`GET /cockpit/today`)뿐이고, 증권사에 실제로 나가는
 *     `[지금 조회]`(`POST /cockpit/refresh`)는 **사용자가 누를 때만** 나간다.
 *     폴링·자동 새로고침도 없다. 대신 **기준 시각(`as_of`)을 항상** 띄운다 —
 *     자동 갱신을 포기한 대가로 "언제 값인지"를 숨기지 않는 것이 이 화면의
 *     계약이다.
 *  3. 실패는 **화면 전체가 죽는 실패**(응답 자체를 못 받음)와 **섹션 실패**가
 *     층이 다르다. 전자에서도 기준 시각 줄과 두 버튼은 남는다 — 다시 시도할
 *     수단까지 사라지면 화면이 아니게 된다.
 */

import { useCallback, useEffect, useState, type ReactNode } from "react";

import styles from "./CockpitView.module.css";
import {
  baselineView,
  formatAsOf,
  formatClock,
  formatQty,
  formatSignedPct,
  formatSignedWon,
  formatWon,
  getCockpitToday,
  levelGapPct,
  orderPriceView,
  orderQtyView,
  orderStateView,
  pnlTone,
  refreshCockpit,
  runStateText,
  staleness,
  type AccountSummary,
  type AlertRow,
  type CockpitToday,
  type OrderRow,
  type OrderStateKind,
  type PnlTone,
  type PositionRow,
  type SectionState,
} from "./cockpit";
import { LoadFailure } from "./LoadFailure";

/** 화면 전체의 조회 상태 — 섹션 상태(`SectionState`)와 층이 다르다. */
type PageState =
  | { state: "loading" }
  | { state: "ok"; value: CockpitToday }
  | { state: "error"; message: string; status: number };

const TONE_CLASS: Record<PnlTone, string | undefined> = {
  up: styles.up,
  down: styles.down,
  flat: undefined,
  unknown: styles.unknown,
};

function toneClass(v: number | null): string {
  return TONE_CLASS[pnlTone(v)] ?? "";
}

/** 섹션 하나를 그리는 껍데기 — **제목은 어떤 경우에도 사라지지 않는다**.
 *  섹션이 통째로 사라지면 "권한이 없어 원래 없는 것"과 구분되지 않는다(F-5).
 *
 *  세 상태가 **눈으로도** 갈린다: 실패는 붉은 실선(`LoadFailure`), 아직 안
 *  물어본 것은 노란 점선, 없음은 회색 점선. */
function Section({
  title,
  what,
  state,
  wide,
  terseUnknown,
  children,
}: {
  title: string;
  /** 실패 문장에 들어갈 짧은 명사 — `계좌`, `보유 종목`. */
  what: string;
  state: SectionState<unknown>;
  wide?: boolean;
  /** 최상위에 같은 안내가 이미 떠 있으면 섹션은 짧게 말한다 (같은 문장 4번 금지). */
  terseUnknown?: boolean;
  children: ReactNode;
}) {
  const clock = formatClock(state.asOf);
  return (
    <section className={`${styles.card}${wide ? ` ${styles.cardWide}` : ""}`}>
      <div className={styles.cardHead}>
        <h3 className={styles.cardTitle}>{title}</h3>
        {clock && (
          <span className={styles.cardClock} title={state.asOf ?? undefined}>
            기준 {clock}
          </span>
        )}
      </div>
      {state.state === "error" ? (
        <LoadFailure what={what} message={state.message} />
      ) : state.state === "unknown" ? (
        <p className={styles.unknown} role="status">
          ⏸ {what} — {terseUnknown ? "아직 조회하지 않았습니다 (위 안내 참조)." : state.message}
        </p>
      ) : (
        children
      )}
    </section>
  );
}

export interface CockpitViewProps {
  /** 테스트가 시계를 고정할 수 있게 열어 둔다 (스냅샷 나이 표시). */
  now?: () => Date;
}

export function CockpitView({ now = () => new Date() }: CockpitViewProps = {}) {
  const [page, setPage] = useState<PageState>({ state: "loading" });
  /** [지금 조회] 진행 중 — 저장된 스냅샷 읽기와 구분한다(하나는 KIS를 부른다). */
  const [refreshing, setRefreshing] = useState(false);
  const [reloading, setReloading] = useState(false);
  /** 조작(=KIS 조회)의 실패. 조회 실패와 자리를 나눈다. */
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setReloading(true);
    setActionError(null);
    try {
      setPage({ state: "ok", value: await getCockpitToday() });
    } catch (e) {
      const err = e as { message?: string; status?: number };
      setPage({
        state: "error",
        message: err.message ?? String(e),
        status: err.status ?? 0,
      });
    } finally {
      setReloading(false);
    }
  }, []);

  // 화면을 열 때 **한 번** — 저장된 스냅샷이라 공짜다. 폴링은 없다.
  useEffect(() => {
    let cancelled = false;
    getCockpitToday().then(
      (v) => {
        if (!cancelled) setPage({ state: "ok", value: v });
      },
      (e: { message?: string; status?: number }) => {
        if (!cancelled) {
          setPage({
            state: "error",
            message: e?.message ?? String(e),
            status: e?.status ?? 0,
          });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, []);

  /** ⚠️ 증권사(KIS) 실호출. **이 함수를 자동으로 부르는 코드는 없다.** */
  const onRefreshNow = useCallback(async () => {
    setRefreshing(true);
    setActionError(null);
    try {
      setPage({ state: "ok", value: await refreshCockpit() });
    } catch (e) {
      // 조회 자체가 실패해도 **이미 화면에 있는 스냅샷은 지우지 않는다** —
      // 오래된 값이라도 "값이 없다"보다 정확하다. 기준 시각이 그 나이를 말한다.
      setActionError((e as Error).message);
    } finally {
      setRefreshing(false);
    }
  }, []);

  const asOf = page.state === "ok" ? page.value.asOf : null;
  const age = staleness(asOf, now());
  const busy = refreshing || reloading;

  return (
    <div className={styles.cockpit}>
      <header className={styles.head}>
        <div className={styles.headText}>
          <h2 className={styles.title}>오늘의 상황판</h2>
          {/* 기준 시각은 **어떤 상태에서도** 자리를 지킨다 — 자동 갱신이 없는
              화면에서 "언제 값인지"가 사라지면 숫자가 거짓말을 시작한다. */}
          <p className={styles.asOf} title={asOf ?? "as_of 없음"}>
            {asOf === null ? formatAsOf(null) : `기준 ${formatAsOf(asOf)}`}
            {age && <span className={styles.age}> · {age.text}</span>}
            <span className={styles.autoOff}> · 자동으로 새로 조회하지 않습니다</span>
          </p>
        </div>
        <div className={styles.headActions}>
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={() => void load()}
            disabled={busy}
            title="저장된 스냅샷을 다시 읽습니다 (증권사 미호출)"
          >
            {reloading ? "읽는 중…" : "다시 읽기"}
          </button>
          <button
            type="button"
            className={styles.kisButton}
            onClick={() => void onRefreshNow()}
            disabled={busy}
            title="증권사(KIS)에 실제 조회 요청을 보내 스냅샷을 새로 만듭니다 (읽기 전용)"
          >
            {refreshing ? "조회 중…" : "지금 조회"}
          </button>
        </div>
      </header>

      <p className={styles.kisNotice}>
        <strong>지금 조회</strong>는 증권사(KIS)에 실제 요청을 보냅니다 — 눌렀을
        때만 나갑니다. 화면을 열거나 켜 두는 것만으로는 조회하지 않으므로, 위
        기준 시각이 지금 보고 있는 값의 시점입니다.
      </p>

      {actionError && (
        <div className={styles.actionError} role="alert">
          지금 조회 실패: {actionError}
          <span className={styles.actionErrorHint}>
            {" "}
            — 아래 값은 그 전 스냅샷 그대로입니다 (지워지지 않았습니다).
          </span>
        </div>
      )}

      {page.state === "loading" ? (
        <p className={styles.muted}>불러오는 중…</p>
      ) : page.state === "error" ? (
        <LoadFailure what="오늘의 상황판" message={page.message}>
          <span className={styles.pageFailureHint}>
            {page.status === 403
              ? " 이 화면은 소유자 계정 전용입니다 (거래 평면)."
              : " 계좌·보유·주문 중 무엇이 있는지조차 알 수 없는 상태입니다."}
          </span>
          <button
            type="button"
            className={styles.retryButton}
            onClick={() => void load()}
            disabled={busy}
          >
            다시 시도
          </button>
        </LoadFailure>
      ) : (
        <>
          {/* 스냅샷이 아예 없는 상태 — 고장이 아니라 **아직 안 물어본 것**이다.
              [지금 조회]가 무엇을 하는지가 여기서 처음으로 의미를 갖는다. */}
          {page.value.topStatus === "never_refreshed" && (
            <p className={styles.neverRefreshed} role="status">
              ⏸ {page.value.topMessage ??
                "아직 계좌를 조회한 적이 없습니다 — [지금 조회]를 누르면 한 번 읽어 옵니다."}
            </p>
          )}
          <Sections today={page.value} />
        </>
      )}
    </div>
  );
}

/** 여섯 섹션 — 서로를 끌고 들어가지 않는다 (부분 성공 허용). */
function Sections({ today }: { today: CockpitToday }) {
  const { account, autotrade, marketGate, positions, orders, alerts } = today;
  // 최상위 안내가 이미 같은 말을 하고 있으면 섹션은 한 줄로 줄인다.
  const terse = today.topStatus === "never_refreshed";
  return (
    <>
      <div className={styles.row}>
        <Section title="계좌" what="계좌" state={account} terseUnknown={terse}>
          {account.state === "ok" && (
            <>
              <dl className={styles.kv}>
                <div className={styles.kvRow}>
                  <dt>예수금</dt>
                  <dd>{formatWon(account.value.cash)}</dd>
                </div>
                <div className={styles.kvRow}>
                  <dt>평가금액</dt>
                  <dd>{formatWon(account.value.totalValue)}</dd>
                </div>
                <div className={styles.kvRow}>
                  <dt>오늘 손익</dt>
                  <dd className={toneClass(account.value.pnlToday)}>
                    {formatSignedWon(account.value.pnlToday)}
                    {" · "}
                    {formatSignedPct(account.value.pnlTodayPct)}
                  </dd>
                </div>
              </dl>
              {/* 기준선이 며칠 전인지는 **스냅샷 시각**과 견줘야 안다.
                  섹션 as_of가 없으면 최상위(같은 스냅샷)로 물러선다. */}
              <Baseline
                account={account.value}
                asOf={account.asOf ?? today.asOf}
              />
            </>
          )}
        </Section>

        <Section
          title="자동매매"
          what="자동매매 상태"
          state={autotrade}
          terseUnknown={terse}
        >
          {autotrade.state === "ok" && (
            <>
              <p className={styles.bigLine}>
                <span
                  className={`${styles.stateBadge} ${
                    styles[`run-${autotrade.value.state}`] ?? ""
                  }`}
                >
                  {runStateText(autotrade.value.state)}
                </span>
              </p>
              <dl className={styles.kv}>
                <div className={styles.kvRow}>
                  <dt>활성 스펙</dt>
                  {/* 이름 = 활성화 시점의 캔버스 키. **라벨일 뿐이고** 실제로
                      도는 것은 그때 저장된 스펙 본문이라, 이름만 적으면 캔버스를
                      고친 뒤 화면이 조용히 거짓말을 한다 — 사본을 뜬 시각을
                      함께 말한다. 이름을 모르면(이름을 받기 전에 활성화됐거나
                      이름 없는 초안) 아는 사실(노드 수)로 말하고, "미설정"은
                      스펙 자체가 없을 때만 쓴다. */}
                  <dd>
                    {autotrade.value.activeSpec !== null ? (
                      <>
                        {autotrade.value.activeSpec}
                        {autotrade.value.activeSpecActivatedAt !== null && (
                          <span className={styles.specStamp}>
                            {formatAsOf(autotrade.value.activeSpecActivatedAt)}{" "}
                            활성화 사본
                          </span>
                        )}
                      </>
                    ) : autotrade.value.activeSpecNodeCount !== null ? (
                      `노드 ${autotrade.value.activeSpecNodeCount}개 (이름 없음)`
                    ) : (
                      <span className={styles.emptyInline}>미설정</span>
                    )}
                  </dd>
                </div>
                <div className={styles.kvRow}>
                  <dt>다음 작업</dt>
                  <dd>
                    {autotrade.value.nextJob ? (
                      `${autotrade.value.nextJob.name}${
                        autotrade.value.nextJob.at
                          ? ` · ${formatAsOf(autotrade.value.nextJob.at)}`
                          : ""
                      }`
                    ) : (
                      <span className={styles.emptyInline}>예정 없음</span>
                    )}
                  </dd>
                </div>
                {autotrade.value.lastProcessedTradeDay !== null && (
                  <div className={styles.kvRow}>
                    <dt>마지막 처리 거래일</dt>
                    <dd>{autotrade.value.lastProcessedTradeDay}</dd>
                  </div>
                )}
              </dl>
              {autotrade.value.stoppedReason !== null && (
                <p className={styles.note}>
                  중지 사유: {autotrade.value.stoppedReason}
                </p>
              )}
            </>
          )}
        </Section>

        <Section
          title="시황 게이트"
          what="시황 게이트"
          state={marketGate}
          terseUnknown={terse}
        >
          {marketGate.state === "ok" && (
            <>
              <p className={styles.bigLine}>
                <span
                  className={`${styles.stateBadge} ${
                    marketGate.value.open === true
                      ? styles.gateOpen
                      : marketGate.value.open === false
                        ? styles.gateClosed
                        : styles.gateUnknown
                  }`}
                >
                  {marketGate.value.open === true
                    ? "열림 — 신규 매수 허용"
                    : marketGate.value.open === false
                      ? "닫힘 — 신규 매수 차단"
                      : "판정 불가"}
                </span>
              </p>
              <p className={styles.note}>
                {marketGate.value.reason !== ""
                  ? marketGate.value.reason
                  : marketGate.value.open === null
                    ? "판정에 필요한 값이 오지 않았습니다 (닫혔다는 뜻이 아닙니다)."
                    : "사유가 오지 않았습니다."}
              </p>
            </>
          )}
        </Section>
      </div>

      <Section
        title="보유 종목"
        what="보유 종목"
        state={positions}
        wide
        terseUnknown={terse}
      >
        {positions.state === "ok" &&
          (positions.value.length === 0 ? (
            <p className={styles.empty}>보유 종목이 없습니다.</p>
          ) : (
            <PositionsTable rows={positions.value} />
          ))}
      </Section>

      <Section title="오늘 주문" what="오늘 주문" state={orders} wide terseUnknown={terse}>
        {orders.state === "ok" &&
          (orders.value.length === 0 ? (
            <p className={styles.empty}>오늘 주문이 없습니다.</p>
          ) : (
            <OrdersTable rows={orders.value} />
          ))}
      </Section>

      <Section title="최근 알림" what="최근 알림" state={alerts} wide terseUnknown={terse}>
        {alerts.state === "ok" &&
          (alerts.value.length === 0 ? (
            <p className={styles.empty}>최근 알림이 없습니다.</p>
          ) : (
            <ul className={styles.alertList}>
              {alerts.value.map((a, i) => (
                <AlertItem key={`${a.at}-${i}`} alert={a} />
              ))}
            </ul>
          ))}
      </Section>
    </>
  );
}

/** 오늘 손익이 **무엇과 비교한 값인가** — 숫자 바로 밑에 붙는다.
 *
 *  이 줄이 없으면 `+142,000원`은 "어제보다 이만큼"으로 읽힌다. 실제로는
 *  기준선이 **마지막으로 계좌를 본 날**이라 연휴 뒤엔 나흘 전일 수 있다
 *  (§6 `baseline_date`). 기준일을 숨기는 순간 위 숫자는 거짓말을 시작한다. */
function Baseline({
  account,
  asOf,
}: {
  account: AccountSummary;
  asOf: string | null;
}) {
  const view = baselineView(account, asOf);
  if (account.pnlToday === null) {
    // "0원"이 아니라 "모른다"다 — 기준선이 없으면 계약이 null을 준다(§6).
    return (
      <p className={styles.note}>
        오늘 손익은 계산되지 않았습니다 — 전일 기준가가 없으면 값이 오지
        않습니다 (0원이라는 뜻이 아닙니다). {view.text}
      </p>
    );
  }
  return (
    <p className={`${styles.note} ${view.known ? "" : styles.baselineBroken}`}>
      {view.known ? `비교 기준: ${view.text}` : view.text}
      {view.stale && (
        <span className={styles.baselineStale}>
          {" "}
          — 전일이 아닙니다 (휴장·연휴를 건너뛴 기준선입니다)
        </span>
      )}
    </p>
  );
}

/** 오늘 주문 — 이 표가 답해야 하는 질문은 하나다: **"샀나 안 샀나."**
 *
 *  그래서 세 가지를 각각 다른 칸에서 말한다.
 *   - **상태**: 접수(=냈다, 체결은 모른다)와 체결(=샀다)이 색·모양으로 갈린다.
 *   - **수량**: 주문 수량과 체결 수량을 뭉개지 않는다(부분 체결이 보인다).
 *   - **가격**: 계획가는 `예정`/`계획` 접두어를 달고 나간다 — 맨 숫자로 나가면
 *     체결가와 구분할 수 없고, 그것이 "샀나"에 대한 오답의 출처가 된다. */
function OrdersTable({ rows }: { rows: OrderRow[] }) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">시각</th>
            <th scope="col">구분</th>
            <th scope="col">종목</th>
            <th scope="col" className={styles.numCol}>
              수량 / 체결
            </th>
            <th scope="col" className={styles.numCol}>
              가격
            </th>
            <th scope="col">상태</th>
            <th scope="col">사유</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((o, i) => (
            <OrderRowView key={`${o.at}-${o.ticker}-${i}`} row={o} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 상태 배지의 생김새 — **접수와 체결이 한눈에 갈리는 것**이 이 표의 전부다. */
const ORDER_STATE_CLASS: Record<OrderStateKind, string> = {
  planned: "orderPlanned",
  sending: "orderSending",
  accepted: "orderAccepted",
  unfilled: "orderUnfilled",
  partial: "orderPartial",
  filled: "orderFilled",
  failed: "orderFailed",
  skipped: "orderSkipped",
  unrecognized: "orderUnrecognized",
};

function OrderRowView({ row }: { row: OrderRow }) {
  const state = orderStateView(row.state);
  const price = orderPriceView(row, state.kind);
  const qty = orderQtyView(row, state.kind);
  // 발굴(D)과 집행(D+1)이 다른 날이면 시각(HH:MM)만으로는 어느 날 것인지
  // 알 수 없다 — 계약이 두 날짜를 다 주므로 다를 때만 적는다.
  const intentNote =
    row.intentDate !== null && row.intentDate !== row.executedDate
      ? `발굴 ${row.intentDate}`
      : null;
  return (
    <tr>
      <td>
        {row.at}
        {intentNote && <span className={styles.cellSub}>{intentNote}</span>}
      </td>
      <td
        className={
          row.side === "매수" ? styles.up : row.side === "매도" ? styles.down : undefined
        }
      >
        {row.side}
      </td>
      <td>{row.ticker}</td>
      <td className={styles.numCol}>
        {qty.label}
        {qty.sub && (
          <span
            className={`${styles.cellSub} ${qty.partial ? styles.partialQty : ""}`}
          >
            {qty.sub}
          </span>
        )}
      </td>
      <td className={styles.numCol}>
        <span
          className={price.kind === "plan" ? styles.plannedPrice : undefined}
          title={price.hint}
        >
          {price.label}
        </span>
        {price.sub && <span className={styles.cellSub}>{price.sub}</span>}
      </td>
      <td>
        <span
          className={`${styles.orderState} ${styles[ORDER_STATE_CLASS[state.kind]] ?? ""}`}
          title={state.hint}
        >
          {state.label}
        </span>
        {/* 모르는 값을 삼키지 않는다 — 원문은 위 배지에 그대로 있고, 여기서
            "화면이 모르는 값"이라고 말한다. 라벨 매핑 누락이 몇 주 뒤 빈 칸으로
            나타나는 것이 이 저장소가 반복해 걷어낸 실패다. */}
        {state.kind === "unrecognized" && (
          <span className={styles.cellSub}>⚠ 화면이 모르는 상태</span>
        )}
      </td>
      <td className={styles.reasonCol}>
        {row.reason !== "" ? (
          row.reason
        ) : (
          <span className={styles.emptyInline}>사유 없음</span>
        )}
      </td>
    </tr>
  );
}

/** 보유 종목 — 손익과 **손절/익절 라인**을 같은 줄에서 읽는다.
 *  라인이 없으면 "미설정"이라고 적는다: 청산 규칙이 하나도 없으면 매도 경로가
 *  한 번도 실행되지 않는다는 사실이 화면에 남아 있어야 한다. */
function PositionsTable({ rows }: { rows: PositionRow[] }) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">종목</th>
            <th scope="col" className={styles.numCol}>
              수량
            </th>
            <th scope="col" className={styles.numCol}>
              평단
            </th>
            <th scope="col" className={styles.numCol}>
              현재가
            </th>
            <th scope="col" className={styles.numCol}>
              손익
            </th>
            <th scope="col">손절 / 익절</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.ticker}>
              <th scope="row" className={styles.nameCell}>
                {p.name}
                <span className={styles.ticker}>{p.ticker}</span>
              </th>
              <td className={styles.numCol}>{formatQty(p.qty)}</td>
              <td className={styles.numCol}>{formatWon(p.avgPrice)}</td>
              <td className={styles.numCol}>{formatWon(p.currentPrice)}</td>
              <td className={`${styles.numCol} ${toneClass(p.pnl)}`}>
                {formatSignedWon(p.pnl)}
                <span className={styles.subPct}>{formatSignedPct(p.pnlPct)}</span>
              </td>
              <td>
                <ExitLevelCell row={p} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ExitLevelCell({ row }: { row: PositionRow }) {
  if (row.exitLevels === null) {
    return (
      <span className={styles.emptyInline}>
        청산 라인 미설정 — 매도 경로가 실행되지 않습니다
      </span>
    );
  }
  const { stopLoss, takeProfit } = row.exitLevels;
  const gap = (level: number | null) => {
    const g = levelGapPct(level, row.currentPrice);
    return g === null ? "" : ` (${formatSignedPct(g)})`;
  };
  return (
    <span className={styles.levels}>
      <span className={styles.stopLoss}>
        손절 {stopLoss === null ? "미설정" : `${formatWon(stopLoss)}${gap(stopLoss)}`}
      </span>
      <span className={styles.takeProfit}>
        익절{" "}
        {takeProfit === null ? "미설정" : `${formatWon(takeProfit)}${gap(takeProfit)}`}
      </span>
    </span>
  );
}

const ALERT_CLASS: Record<AlertRow["level"], string> = {
  info: "alertInfo",
  warn: "alertWarn",
  error: "alertError",
};

const ALERT_TEXT: Record<AlertRow["level"], string> = {
  info: "안내",
  warn: "주의",
  error: "이상",
};

function AlertItem({ alert }: { alert: AlertRow }) {
  return (
    <li className={styles.alertRow}>
      <span className={`${styles.alertChip} ${styles[ALERT_CLASS[alert.level]]}`}>
        {ALERT_TEXT[alert.level]}
      </span>
      <span className={styles.alertTime}>{formatAsOf(alert.at)}</span>
      <span className={styles.alertMessage}>{alert.message}</span>
    </li>
  );
}
