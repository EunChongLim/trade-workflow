import { useCallback, useEffect, useRef, useState } from "react";

import {
  deleteActiveSpec,
  getActiveSpec,
  getAutotradeStatus,
  getPaperBalance,
  getRecentFills,
  getRecentOrders,
  putActiveSpec,
} from "./api";
import {
  activationConfirmText,
  deriveAutotradeBadge,
  type AutotradeTone,
} from "./autotrade-health";
import styles from "./AutotradeModal.module.css";
import { LoadFailure } from "./LoadFailure";
import { useModalChrome } from "./modal-chrome";
import type {
  AutotradeStatus,
  KisItemsEnvelope,
  PaperBalanceItem,
  PipelineSpec,
  RecentFill,
  RecentOrder,
} from "./types";
import { autotradeActivationIssues, tradeMode } from "./validate";

/** App이 캔버스 nodes/edges/library를 소유 — 구조검증(validate.ts 재사용)
 *  통과 시 스펙, 실패 시 이슈. autotrade 정책(Trade 실테스트)은 백엔드 422. */
export type ActivationSpec =
  | { spec: PipelineSpec }
  | { issues: string[] };

export interface AutotradeModalProps {
  open: boolean;
  onClose: () => void;
  buildActivationSpec: () => ActivationSpec;
  /** 활성화할 때 함께 보낼 캔버스 키 — **이름표일 뿐이다.** 실제로 도는 것은
   *  활성화 시점에 저장되는 스펙 본문이라, 나중에 이 캔버스를 고쳐도 계좌에서
   *  도는 것은 그때의 사본이다. 저장하지 않은 초안 캔버스는 이름이 없으므로
   *  `undefined`이고, 그때 상황판·알림은 "이름 없음"이라고 정직하게 말한다. */
  canvasKey?: string;
}

/** 조회 하나의 상태 — **"실패"와 "없음"이 서로 다른 값이다** (감사 마찰 #2).
 *
 *  이전에는 5개 조회를 `Promise.all` 하나로 묶어서, 가장 잘 깨지는 KIS
 *  잔고조회가 레이트 리밋에 걸리면 상태·활성스펙·주문·체결이 **전부 `null`**이
 *  됐다. 그 `null`을 렌더가 "비활성 · 활성 스펙 없음 · 주문 기록 없음"으로
 *  찍었다 — 자동매매가 돌면서 주문을 내고 있어도 같은 화면이었다.
 *
 *  타입에서 못 하게 만든다: `error`는 `ok`가 아니고, `ok`의 빈 배열만이
 *  "없음"이다. `idle`은 **아직 묻지 않았다**(KIS 섹션의 기본값, 마찰 D). */
type Loadable<T> =
  | { state: "loading" }
  | { state: "ok"; value: T }
  | { state: "error"; message: string };

/** 사용자가 누르기 전까지 **아직 묻지 않은** 조회 (KIS 평면, 마찰 D). */
type Deferred<T> = Loadable<T> | { state: "idle" };

const LOADING = { state: "loading" } as const;
const IDLE = { state: "idle" } as const;

function settled<T>(r: PromiseSettledResult<T>): Loadable<T> {
  return r.status === "fulfilled"
    ? { state: "ok", value: r.value }
    : { state: "error", message: (r.reason as Error).message };
}

const TONE_CLASS: Record<AutotradeTone, string> = {
  active: styles.badgeActive,
  stopped: styles.badgeStopped,
  idle: styles.badgeIdle,
  unreachable: styles.badgeUnreachable,
};

/** 섹션 하나가 조회에 실패했다는 표시 — `.empty`("없음")와 눈으로 갈린다.
 *
 *  이 모달의 문장·생김새가 감사에서 "모범"으로 꼽혔으므로, 설정·이력·로그인
 *  화면이 같은 말을 하도록 `LoadFailure`로 끌어올렸다 (F-5·F-12·F-13). */
const Failure = LoadFailure;

export function AutotradeModal({
  open,
  onClose,
  buildActivationSpec,
  canvasKey,
}: AutotradeModalProps) {
  // 조회 5개가 서로를 끌고 들어가지 않도록 **상태도 5벌**이다.
  const [status, setStatus] = useState<Loadable<AutotradeStatus>>(LOADING);
  const [activeSpec, setActiveSpec] =
    useState<Loadable<PipelineSpec | null>>(LOADING);
  const [orders, setOrders] = useState<Loadable<RecentOrder[]>>(LOADING);
  // KIS 평면 둘은 **열자마자 쏘지 않는다** (감사 F1 / 기능리뷰 D8):
  // 모달을 열었을 뿐인데 실계좌 API가 나가던 것이 레이트 리밋 실패의 원인이자
  // 이 저장소의 "무거운 작업은 명시적 실행" 방침 위반이었다.
  const [fills, setFills] =
    useState<Deferred<KisItemsEnvelope<RecentFill>>>(IDLE);
  const [balance, setBalance] =
    useState<Deferred<KisItemsEnvelope<PaperBalanceItem>>>(IDLE);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  // 조작(활성화/중지)의 실패 — 조회 실패와 섞이지 않도록 자리를 나눈다.
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  // Esc 닫기 + 포커스 트랩 + 포커스 복원 — 공용 한 벌 (F-3: Tab 12회에
  // 캔버스의 `노드 검색`까지 빠져나가던 자리).
  useModalChrome({ open, onClose, dialogRef });

  /** KIS를 부르지 않는 로컬 조회 3종. 새로고침·활성화 후 재조회가 이것. */
  const loadLocal = useCallback(async () => {
    setStatus(LOADING);
    setActiveSpec(LOADING);
    setOrders(LOADING);
    const [st, sp, ro] = await Promise.allSettled([
      getAutotradeStatus(),
      getActiveSpec(),
      getRecentOrders(),
    ]);
    setStatus(settled(st));
    setActiveSpec(settled(sp));
    setOrders(
      ro.status === "fulfilled"
        ? { state: "ok", value: ro.value.items }
        : { state: "error", message: (ro.reason as Error).message },
    );
    if (st.status === "fulfilled") setCheckedAt(new Date());
  }, []);

  const loadFills = useCallback(async () => {
    setFills(LOADING);
    try {
      setFills({ state: "ok", value: await getRecentFills() });
    } catch (e) {
      setFills({ state: "error", message: (e as Error).message });
    }
  }, []);

  const loadBalance = useCallback(async () => {
    setBalance(LOADING);
    try {
      setBalance({ state: "ok", value: await getPaperBalance() });
    } catch (e) {
      setBalance({ state: "error", message: (e as Error).message });
    }
  }, []);

  // SettingsModal과 동일 — 효과 본문은 setState 없는 fetch만, setState는
  // .then 콜백(취소 가드)에서. (set-state-in-effect 회피.) 초기값이 이미
  // LOADING/IDLE이라 여는 시점에 동기 setState가 필요 없다.
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    Promise.allSettled([
      getAutotradeStatus(),
      getActiveSpec(),
      getRecentOrders(),
    ]).then(([st, sp, ro]) => {
      if (cancelled) return;
      setStatus(settled(st));
      setActiveSpec(settled(sp));
      setOrders(
        ro.status === "fulfilled"
          ? { state: "ok", value: ro.value.items }
          : { state: "error", message: (ro.reason as Error).message },
      );
      if (st.status === "fulfilled") setCheckedAt(new Date());
    });
    return () => {
      cancelled = true;
      setStatus(LOADING);
      setActiveSpec(LOADING);
      setOrders(LOADING);
      setFills(IDLE);
      setBalance(IDLE);
      setCheckedAt(null);
      setError(null);
    };
  }, [open]);

  if (!open) return null;

  const refresh = () => {
    setError(null);
    loadLocal().catch((e) => setError((e as Error).message));
  };

  const onActivate = async () => {
    const built = buildActivationSpec();
    if ("issues" in built) {
      setError(built.issues.join("\n"));
      return;
    }
    // 무인 데몬에 전략을 맡기기 직전 — 백엔드 PUT 가드와 같은 사실을 먼저
    // 보여 준다. 최종 방어선은 백엔드 422, 여기는 조기 안내 (validate.ts 패턴).
    const activationIssues = autotradeActivationIssues(built.spec);
    if (activationIssues.length > 0) {
      setError(activationIssues.join("\n\n"));
      return;
    }
    // 확인 대화상자 (감사 마찰 #4) — **네트워크 왕복 앞**에 둔다. 취소하면
    // 아무 상태도 바뀌지 않는다. 실행 버튼의 실주문 confirm과 같은 패턴.
    const ok = window.confirm(
      activationConfirmText({
        nodeCount: built.spec.nodes.length,
        tradeModes: built.spec.nodes
          .filter((n) => n.type === "trade")
          .map((n) => tradeMode(n.params ?? {})),
        replacing:
          activeSpec.state === "ok" ? activeSpec.value !== null : null,
        now: new Date(),
      }),
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await putActiveSpec(built.spec, canvasKey);
      await loadLocal();
    } catch (e) {
      // 백엔드 422 detail(Trade 실테스트 노드 필요 등)이 곧 메시지.
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** 킬 스위치 — **확인 없이 즉시**. 안전한 방향에는 마찰을 두지 않는다. */
  const onDeactivate = async () => {
    setBusy(true);
    setError(null);
    try {
      await deleteActiveSpec();
      await loadLocal();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // 킬 스위치가 잠기는 유일한 조건: **활성 스펙이 없다는 것을 확실히 알 때**
  // (감사 마찰 #1). 조회에 실패해 모르는 상태(`error`)나 아직 안 온 상태
  // (`loading`)에서는 **끌 수 있다** — 끄는 것은 안전한 방향이므로
  // "모르겠으면 막는다"가 아니라 "모르겠으면 끌 수 있게 한다"가 맞다.
  const knownNoSpec = status.state === "ok" && !status.value.has_active_spec;
  const stopHint = knownNoSpec
    ? "활성 스펙이 없습니다 — 끌 것이 없습니다."
    : status.state === "ok"
      ? "활성 스펙을 즉시 해제합니다 (확인 없음)."
      : "상태를 읽지 못했지만 중지는 언제나 가능합니다 — 눌러도 안전합니다.";

  const badge =
    status.state === "ok"
      ? deriveAutotradeBadge({
          status: status.value,
          reachable: true,
          checkedAt,
          now: new Date(),
        })
      : status.state === "error"
        ? deriveAutotradeBadge({
            status: null,
            reachable: false,
            checkedAt,
            now: new Date(),
          })
        : null;

  const tradeModes =
    activeSpec.state === "ok" && activeSpec.value
      ? activeSpec.value.nodes
          .filter((n) => n.type === "trade")
          .map((n) => String((n.params ?? {})["mode"] ?? "?"))
      : [];

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label="자동매매"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <span className={styles.title}>자동매매</span>
          <button
            type="button"
            className={styles.close}
            onClick={onClose}
            aria-label="닫기"
            title="닫기 (Esc)"
          >
            ✕
          </button>
        </header>

        <div className={styles.body}>
          {error && <p className={styles.error}>{error}</p>}

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>상태</h4>
            {badge === null ? (
              <p className={styles.muted}>상태 확인 중…</p>
            ) : (
              <>
                {/* 헤더 배지와 **같은 언어**를 쓴다 — 가동 중/중지/대기/연결 끊김.
                    조회 실패가 "비활성"으로 찍히던 자리가 여기였다. */}
                <div className={styles.statusLine}>
                  <span
                    className={`${styles.badge} ${TONE_CLASS[badge.tone]}`}
                    title={badge.title}
                  >
                    {badge.text}
                  </span>
                  <span className={styles.muted}>
                    마지막 처리 거래일:{" "}
                    {status.state === "ok"
                      ? (status.value.last_processed_trade_day ?? "—")
                      : "알 수 없음"}
                  </span>
                </div>
                {status.state === "error" ? (
                  <Failure what="상태" message={status.message} />
                ) : status.state === "ok" &&
                  status.value.stopped &&
                  status.value.stopped_reason ? (
                  <p className={styles.muted}>
                    중지 사유: {status.value.stopped_reason} (재활성하면
                    오늘부터 전진 재개)
                  </p>
                ) : null}
              </>
            )}
          </section>

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>활성 스펙</h4>
            {activeSpec.state === "loading" ? (
              <p className={styles.muted}>불러오는 중…</p>
            ) : activeSpec.state === "error" ? (
              <Failure what="활성 스펙" message={activeSpec.message} />
            ) : activeSpec.value ? (
              <p className={styles.muted}>
                {/* 이름은 라벨이고 도는 것은 저장된 본문이다 — 이름을 모르면
                    (이름을 받기 전에 활성화됐거나 이름 없는 초안) 지어내지 않고
                    그렇게 말한다. */}
                {status.state === "ok"
                  ? (status.value.active_spec_key ?? "이름 없음")
                  : "이름 확인 불가"}{" "}
                · 노드 {activeSpec.value.nodes.length}개 · Trade 모드:{" "}
                {tradeModes.length > 0 ? tradeModes.join(", ") : "없음"}
              </p>
            ) : (
              <p className={styles.empty}>
                활성 스펙 없음 — 캔버스 파이프라인을 활성화하세요.
              </p>
            )}
            {/* 활성화 버튼이 "내가 검증한 것과 다른 것이 돈다"를 숨기지
                않도록 상시 고지한다. 백엔드 PUT 가드와 같은 사실. */}
            <p className={styles.notice}>
              무인 실행은 <strong>발굴 역할만</strong> 실행합니다 —
              타점·퇴출·청산 역할에 배선한 노드는 실행되지 않으므로 그런
              스펙은 활성화되지 않습니다. 청산은 Trade 노드의{" "}
              <code>stop_loss_pct</code>·<code>take_profit_pct</code>·
              <code>account_stop_pct</code> 파라미터로 배선하세요 (최소 1개
              필수 — 없으면 매도 경로가 한 번도 실행되지 않습니다).
            </p>
          </section>

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>
              최근 주문 시도 (제출 상태)
            </h4>
            {orders.state === "loading" ? (
              <p className={styles.muted}>불러오는 중…</p>
            ) : orders.state === "error" ? (
              <Failure what="주문 기록" message={orders.message} />
            ) : orders.value.length > 0 ? (
              <div className={styles.list}>
                {orders.value.map((o, i) => (
                  <div className={styles.listRow} key={i}>
                    <span>
                      {o.trade_date} {o.ticker} {o.side} {o.ordered_qty}
                    </span>
                    <span
                      className={
                        o.submit_status === "rejected"
                          ? styles.rejected
                          : undefined
                      }
                    >
                      {o.submit_status}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.empty}>주문 기록 없음</p>
            )}
          </section>

          <section className={styles.section}>
            <div className={styles.sectionHead}>
              <h4 className={styles.sectionTitle}>최근 체결 (KIS 실제)</h4>
              <button
                type="button"
                className={styles.inlineButton}
                onClick={loadFills}
                disabled={fills.state === "loading"}
                title="KIS 모의계좌에 실제 조회 요청을 보냅니다 (읽기 전용)"
              >
                {fills.state === "idle" ? "KIS 조회" : "다시 조회"}
              </button>
            </div>
            {fills.state === "idle" ? (
              <p className={styles.empty}>
                KIS 실호출이라 자동으로 조회하지 않습니다 — 필요할 때 위
                버튼으로 조회하세요.
              </p>
            ) : fills.state === "loading" ? (
              <p className={styles.muted}>KIS 조회 중…</p>
            ) : fills.state === "error" ? (
              <Failure what="체결" message={fills.message} />
            ) : !fills.value.kis_connected ? (
              <p className={styles.muted}>
                KIS 모의 미연결 (KIS_TRADE_* 미설정)
              </p>
            ) : fills.value.items.length > 0 ? (
              <div className={styles.list}>
                {fills.value.items.map((f, i) => (
                  <div className={styles.listRow} key={i}>
                    <span>
                      {f.time} {f.ticker} {f.side} {f.filled_qty}
                    </span>
                    <span>@ {f.avg_price}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.empty}>체결 없음</p>
            )}
          </section>

          <section className={styles.section}>
            <div className={styles.sectionHead}>
              <h4 className={styles.sectionTitle}>모의 잔고 (KIS)</h4>
              <button
                type="button"
                className={styles.inlineButton}
                onClick={loadBalance}
                disabled={balance.state === "loading"}
                title="KIS 모의계좌에 실제 조회 요청을 보냅니다 (읽기 전용)"
              >
                {balance.state === "idle" ? "KIS 조회" : "다시 조회"}
              </button>
            </div>
            {balance.state === "idle" ? (
              <p className={styles.empty}>
                KIS 실호출이라 자동으로 조회하지 않습니다 — 필요할 때 위
                버튼으로 조회하세요.
              </p>
            ) : balance.state === "loading" ? (
              <p className={styles.muted}>KIS 조회 중…</p>
            ) : balance.state === "error" ? (
              <Failure what="잔고" message={balance.message} />
            ) : !balance.value.kis_connected ? (
              <p className={styles.muted}>
                KIS 모의 미연결 (KIS_TRADE_* 미설정)
              </p>
            ) : balance.value.items.length > 0 ? (
              <div className={styles.list}>
                {balance.value.items.map((b, i) => (
                  <div className={styles.listRow} key={i}>
                    <span>
                      {b.ticker} {b.qty}주
                    </span>
                    <span>평단 {b.avg_price}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className={styles.empty}>보유 없음</p>
            )}
          </section>
        </div>

        <footer className={styles.footer}>
          <div className={styles.footerRight}>
            <button
              type="button"
              className={styles.primaryButton}
              onClick={onActivate}
              disabled={busy}
              title="현재 캔버스 파이프라인을 단일 활성 자동매매 스펙으로 (확인 후 적용)"
            >
              {busy ? "처리 중…" : "현재 캔버스 활성화"}
            </button>
            <button
              type="button"
              className={styles.dangerButton}
              onClick={onDeactivate}
              disabled={busy || knownNoSpec}
              title={stopHint}
            >
              자동매매 중지
            </button>
          </div>
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={refresh}
            disabled={busy}
            title="상태·활성 스펙·주문 기록만 다시 읽습니다 (KIS 미호출)"
          >
            새로고침
          </button>
        </footer>
      </div>
    </div>
  );
}
