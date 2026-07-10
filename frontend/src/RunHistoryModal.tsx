/** 실행 이력 모달 — 현재 캔버스 키의 과거 런 목록 + 재열람.
 *
 *  StreamSets History 탭의 최소형 번역 (.scratch/streamsets-ux/issues/03).
 *  과거 런은 모달 안에서 BacktestMetricsView를 재사용해 렌더 — App의
 *  runResult 슬롯(라이브 실행)은 건드리지 않는다.
 */

import { useCallback, useEffect, useState } from "react";

import {
  getRunRecord,
  listRunHistory,
  type RunHistoryItem,
  type RunRecordDetail,
} from "./api";
import { BacktestMetricsView } from "./BacktestMetricsView";
import styles from "./RunHistoryModal.module.css";

export interface RunHistoryModalProps {
  open: boolean;
  onClose: () => void;
  /** 이 모달이 보여주는 캔버스 키 (캔버스 스코프화 투명화 규약). */
  workspaceKey: string;
}

function fmtPct(v: number | null | undefined): string {
  return typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "—";
}

function fmtAt(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function RunHistoryModal({
  open,
  onClose,
  workspaceKey,
}: RunHistoryModalProps) {
  const [items, setItems] = useState<RunHistoryItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<RunRecordDetail | null>(null);

  // WorkspaceMenu 관례 — setState는 fetch 완료 시점에만 (cancelled 가드).
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    listRunHistory(workspaceKey)
      .then((list) => {
        if (cancelled) return;
        setItems(list);
        setError(null);
        setDetail(null); // 목록 새로고침 = 상세 열람 종료 (캔버스 전환 잔존 방지)
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [open, workspaceKey]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const openDetail = useCallback((runId: string) => {
    setError(null);
    getRunRecord(runId)
      .then(setDetail)
      .catch((e: Error) => setError(e.message));
  }, []);

  if (!open) return null;

  // 과거 런 렌더용 행 합성 — BacktestMetricsView는 rows[0]의
  // metrics/equity_curve를 읽는다 (요약에 보존된 것 그대로).
  const detailSummary = detail?.trade_summaries[0];
  const detailRows = detailSummary
    ? [
        {
          metrics: detailSummary.metrics,
          equity_curve: detailSummary.equity_curve,
          capital_curve: detailSummary.capital_curve,
        } as Record<string, unknown>,
      ]
    : [];

  return (
    <div className={styles.overlay} onClick={onClose}>
      <div className={styles.panel} onClick={(e) => e.stopPropagation()}>
        <div className={styles.header}>
          <h2 className={styles.title}>
            🕘 실행 이력 — <code>{workspaceKey}</code>
          </h2>
          <button type="button" className={styles.close} onClick={onClose}>
            ✕
          </button>
        </div>

        {error && <p className={styles.error}>이력 로드 실패: {error}</p>}

        {detail ? (
          <div className={styles.detail}>
            <div className={styles.detailBar}>
              <button
                type="button"
                className={styles.back}
                onClick={() => setDetail(null)}
              >
                ← 목록
              </button>
              <span className={styles.pastBadge}>
                과거 런 열람 중 · {fmtAt(detail.at)}
                {detail.reference_time ? ` · 기준일 ${detail.reference_time}` : ""}
              </span>
            </div>
            {detailSummary ? (
              <BacktestMetricsView rows={detailRows} />
            ) : (
              <div className={styles.noTrade}>
                <p>Trade 노드가 없는 런 — 노드별 통과 행 수:</p>
                <ul>
                  {Object.entries(detail.node_row_counts).map(([nid, n]) => (
                    <li key={nid}>
                      <code>{nid}</code>: {n}건
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {detail.spec_nodes.length > 0 && (
              <p className={styles.specNote}>
                스펙 스냅샷: {detail.spec_nodes.map((n) => n.type).join(" → ")}
              </p>
            )}
          </div>
        ) : items.length === 0 ? (
          <p className={styles.empty}>
            이 캔버스의 실행 기록이 없습니다. 백테스트를 실행하면 여기에
            쌓입니다.
          </p>
        ) : (
          <table className={styles.table}>
            <thead>
              <tr>
                <th>시각</th>
                <th>기준일</th>
                <th>수익률</th>
                <th>MDD</th>
                <th>승률</th>
                <th>거래</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr
                  key={it.run_id}
                  className={styles.row}
                  onClick={() => openDetail(it.run_id)}
                  title="클릭하면 이 런의 메트릭·에쿼티 곡선을 다시 봅니다"
                >
                  <td>{fmtAt(it.at)}</td>
                  <td>{it.reference_time ?? "—"}</td>
                  <td
                    className={
                      typeof it.summary.total_return === "number"
                        ? it.summary.total_return >= 0
                          ? styles.pos
                          : styles.neg
                        : undefined
                    }
                  >
                    {fmtPct(it.summary.total_return)}
                  </td>
                  <td>{fmtPct(it.summary.max_drawdown)}</td>
                  <td>{fmtPct(it.summary.win_rate)}</td>
                  <td>{it.summary.trade_count ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
