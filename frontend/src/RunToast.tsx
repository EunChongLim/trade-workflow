/** 백테스트/파이프라인 실행 완료·실패 토스트 (이슈 06).
 *
 *  완료 피드백을 보여줄 화면(연구실의 ActiveRunPanel, 캔버스의 결과 패널)이
 *  **지금 안 보일 때만** App이 띄운다 — 보이는 결과 옆에 같은 말을 한 번 더
 *  하지 않는다(WorkspaceToast의 단일 토스트·노이즈 회피 관례).
 *
 *  완료(done)는 8초 뒤 스스로 닫히지만 실패(error)는 사용자가 닫을 때까지
 *  남는다 — 실패 강조가 이슈의 요구사항이고, 지나가는 토스트로는 "실패했다"가
 *  전달되지 않을 수 있다.
 */

import { useEffect } from "react";

import styles from "./RunToast.module.css";

export interface RunToastProps {
  kind: "done" | "error";
  message: string;
  actionLabel: string;
  onAction: () => void;
  onDismiss: () => void;
  autoDismissMs?: number;
}

export function RunToast({
  kind,
  message,
  actionLabel,
  onAction,
  onDismiss,
  autoDismissMs = 8000,
}: RunToastProps) {
  useEffect(() => {
    if (kind === "error") return; // 실패는 자동으로 사라지지 않는다
    const t = setTimeout(onDismiss, autoDismissMs);
    return () => clearTimeout(t);
  }, [kind, message, onDismiss, autoDismissMs]);

  return (
    <div
      className={`${styles.toast}${kind === "error" ? ` ${styles.failed}` : ""}`}
      role={kind === "error" ? "alert" : "status"}
      aria-live={kind === "error" ? "assertive" : "polite"}
    >
      <span className={styles.message}>{message}</span>
      <button type="button" className={styles.actionButton} onClick={onAction}>
        {actionLabel}
      </button>
      <button
        type="button"
        className={styles.dismissButton}
        onClick={onDismiss}
        aria-label="닫기"
      >
        ✕
      </button>
    </div>
  );
}
