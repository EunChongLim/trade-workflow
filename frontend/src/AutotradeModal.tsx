import { useCallback, useEffect, useState } from "react";

import {
  deleteActiveSpec,
  getActiveSpec,
  getAutotradeStatus,
  getPaperBalance,
  getRecentFills,
  getRecentOrders,
  putActiveSpec,
} from "./api";
import styles from "./AutotradeModal.module.css";
import type {
  AutotradeStatus,
  KisItemsEnvelope,
  PaperBalanceItem,
  PipelineSpec,
  RecentFill,
  RecentOrder,
} from "./types";
import { autotradeActivationIssues } from "./validate";

/** App이 캔버스 nodes/edges/library를 소유 — 구조검증(validate.ts 재사용)
 *  통과 시 스펙, 실패 시 이슈. autotrade 정책(Trade 실테스트)은 백엔드 422. */
export type ActivationSpec =
  | { spec: PipelineSpec }
  | { issues: string[] };

export interface AutotradeModalProps {
  open: boolean;
  onClose: () => void;
  buildActivationSpec: () => ActivationSpec;
}

export function AutotradeModal({
  open,
  onClose,
  buildActivationSpec,
}: AutotradeModalProps) {
  const [status, setStatus] = useState<AutotradeStatus | null>(null);
  const [activeSpec, setActiveSpec] = useState<PipelineSpec | null>(null);
  const [orders, setOrders] = useState<RecentOrder[]>([]);
  const [fills, setFills] = useState<KisItemsEnvelope<RecentFill> | null>(
    null,
  );
  const [balance, setBalance] = useState<
    KisItemsEnvelope<PaperBalanceItem> | null
  >(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    const [st, sp, ro, rf, pb] = await Promise.all([
      getAutotradeStatus(),
      getActiveSpec(),
      getRecentOrders(),
      getRecentFills(),
      getPaperBalance(),
    ]);
    setStatus(st);
    setActiveSpec(sp);
    setOrders(ro.items);
    setFills(rf);
    setBalance(pb);
    setLoaded(true);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  // SettingsModal과 동일 — 효과 본문은 setState 없는 fetch만, setState는
  // .then/.catch 콜백(취소 가드)에서. (set-state-in-effect 회피.)
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    Promise.all([
      getAutotradeStatus(),
      getActiveSpec(),
      getRecentOrders(),
      getRecentFills(),
      getPaperBalance(),
    ])
      .then(([st, sp, ro, rf, pb]) => {
        if (cancelled) return;
        setStatus(st);
        setActiveSpec(sp);
        setOrders(ro.items);
        setFills(rf);
        setBalance(pb);
        setLoaded(true);
      })
      .catch((e) => {
        if (!cancelled) setError((e as Error).message);
      });
    return () => {
      cancelled = true;
      setLoaded(false);
      setError(null);
      setStatus(null);
      setActiveSpec(null);
      setOrders([]);
      setFills(null);
      setBalance(null);
    };
  }, [open]);

  if (!open) return null;

  const loading = !loaded && !error;

  const refresh = () => {
    setError(null);
    loadAll().catch((e) => setError((e as Error).message));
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
    setBusy(true);
    setError(null);
    try {
      await putActiveSpec(built.spec);
      await loadAll();
    } catch (e) {
      // 백엔드 422 detail(Trade 실테스트 노드 필요 등)이 곧 메시지.
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const onDeactivate = async () => {
    setBusy(true);
    setError(null);
    try {
      await deleteActiveSpec();
      await loadAll();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const tradeModes = activeSpec
    ? activeSpec.nodes
        .filter((n) => n.type === "trade")
        .map((n) => String((n.params ?? {})["mode"] ?? "?"))
    : [];

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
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
          {loading ? (
            <p className={styles.muted}>불러오는 중…</p>
          ) : (
            <>
              <section className={styles.section}>
                <h4 className={styles.sectionTitle}>상태</h4>
                <div className={styles.statusLine}>
                  {status?.active ? (
                    <span
                      className={`${styles.badge} ${styles.badgeActive}`}
                    >
                      가동 중
                    </span>
                  ) : status?.stopped ? (
                    <span
                      className={`${styles.badge} ${styles.badgeStopped}`}
                    >
                      중지됨
                    </span>
                  ) : (
                    <span className={`${styles.badge} ${styles.badgeIdle}`}>
                      비활성
                    </span>
                  )}
                  <span className={styles.muted}>
                    마지막 처리 거래일:{" "}
                    {status?.last_processed_trade_day ?? "—"}
                  </span>
                </div>
                {status?.stopped && status.stopped_reason && (
                  <p className={styles.muted}>
                    중지 사유: {status.stopped_reason} (재활성하면 오늘부터
                    전진 재개)
                  </p>
                )}
              </section>

              <section className={styles.section}>
                <h4 className={styles.sectionTitle}>활성 스펙</h4>
                {activeSpec ? (
                  <p className={styles.muted}>
                    노드 {activeSpec.nodes.length}개 · Trade 모드:{" "}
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
                {orders.length > 0 ? (
                  <div className={styles.list}>
                    {orders.map((o, i) => (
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
                <h4 className={styles.sectionTitle}>최근 체결 (KIS 실제)</h4>
                {fills && !fills.kis_connected ? (
                  <p className={styles.muted}>
                    KIS 모의 미연결 (KIS_TRADE_* 미설정)
                  </p>
                ) : fills && fills.items.length > 0 ? (
                  <div className={styles.list}>
                    {fills.items.map((f, i) => (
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
                <h4 className={styles.sectionTitle}>모의 잔고 (KIS)</h4>
                {balance && !balance.kis_connected ? (
                  <p className={styles.muted}>
                    KIS 모의 미연결 (KIS_TRADE_* 미설정)
                  </p>
                ) : balance && balance.items.length > 0 ? (
                  <div className={styles.list}>
                    {balance.items.map((b, i) => (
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
            </>
          )}
        </div>

        <footer className={styles.footer}>
          <div className={styles.footerRight}>
            <button
              type="button"
              className={styles.primaryButton}
              onClick={onActivate}
              disabled={busy || loading}
              title="현재 캔버스 파이프라인을 단일 활성 자동매매 스펙으로"
            >
              {busy ? "처리 중…" : "현재 캔버스 활성화"}
            </button>
            <button
              type="button"
              className={styles.dangerButton}
              onClick={onDeactivate}
              disabled={busy || loading || !status?.has_active_spec}
            >
              비활성화
            </button>
          </div>
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={refresh}
            disabled={busy}
          >
            새로고침
          </button>
        </footer>
      </div>
    </div>
  );
}
