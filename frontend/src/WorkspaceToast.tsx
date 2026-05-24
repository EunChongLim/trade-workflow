/** 워크스페이스 갱신 알림 토스트 (ADR 0007 결정 5번, slice 3 그릴 1).
 *
 *  단일 토스트 표시 (다중 갱신 스택 안 함 — 1인용 도구 노이즈 회피). 8초 자동 dismiss.
 *  [열기] 액션은 props.onAction이 처리 — 사용자 작업 보호용 *다시 로드* 액션도 같은 슬롯.
 */

import { useEffect } from "react";

import styles from "./WorkspaceToast.module.css";
import type { WorkspaceEvent } from "./workspaces";

export type ToastVariant = "open" | "reload";

export interface WorkspaceToastProps {
  event: WorkspaceEvent;
  variant: ToastVariant;
  onAction: () => void;
  onDismiss: () => void;
  autoDismissMs?: number;
}

export function WorkspaceToast({
  event,
  variant,
  onAction,
  onDismiss,
  autoDismissMs = 8000,
}: WorkspaceToastProps) {
  useEffect(() => {
    const t = setTimeout(onDismiss, autoDismissMs);
    return () => clearTimeout(t);
  }, [event, onDismiss, autoDismissMs]);

  const label = `${event.namespace}/${event.name}`;
  const isDelete = event.type === "workspace_deleted";
  const verb = isDelete
    ? "이(가) 삭제됐습니다"
    : variant === "reload"
      ? "이(가) 외부에서 갱신됐습니다"
      : "이(가) 갱신됐습니다";
  const actionLabel = variant === "reload" ? "다시 로드" : "열기";

  return (
    <div className={styles.toast} role="status" aria-live="polite">
      <span className={styles.message}>
        <strong>{label}</strong> {verb}
      </span>
      {!isDelete && (
        <button
          type="button"
          className={styles.actionButton}
          onClick={onAction}
        >
          {actionLabel}
        </button>
      )}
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
