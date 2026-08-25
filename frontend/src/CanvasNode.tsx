import { Handle, Position, type NodeProps } from "@xyflow/react";

import styles from "./CanvasNode.module.css";
import { isOrderPlacingTrade } from "./live-order";
import type { NodeCategory, NodeRunStatus } from "./types";

export interface CanvasNodeData extends Record<string, unknown> {
  label: string; // display_name
  type: string; // backend type_name
  category: NodeCategory;
  params: Record<string, unknown>;
  status?: NodeRunStatus;
  /** 마지막 실행에서 이 노드를 통과한 행(종목) 수 — funnel을 캔버스에서 읽는다. */
  rowCount?: number;
  /** 편집 중 구조 검증 위반 사유 — 조용한 노랑 배지 (실행 실패 빨강과 구분). */
  warning?: string;
  /** 우회(bypass) — 지우지 않고 층만 뺀 상태. 실행 시 입력을 그대로 통과.
   *  (.scratch/product-benchmark/issues/07) */
  disabled?: boolean;
}

/** 메타(Trade) 노드의 역할 입력 포트 — 백엔드 EdgeSpec.target_port와 1:1.
 *  순서 = 세로 배치 순서. 발굴이 기본 포트(핸들 없이 붙은 옛 엣지도 발굴). */
const ROLE_HANDLES = ["발굴", "타점", "퇴출", "청산"] as const;

export function CanvasNode({ data, selected }: NodeProps) {
  const d = data as CanvasNodeData;
  const showTarget = d.category !== "source" && d.category !== "meta";
  const showSource = d.category !== "output" && d.category !== "meta";
  const status = d.status;
  const bypassed = d.disabled === true;
  // 이 노드가 실행되면 **실제 주문**이 나간다 (감사 마찰 #3).
  // 시뮬과 픽셀 단위로 같던 자리 — 캔버스에서 먼저 갈린다.
  const orderPlacing = isOrderPlacingTrade(d.type, d.params, bypassed);
  const orderTitle = orderPlacing
    ? `실주문 노드 — 실행하면 ${d.params?.["mode"]} 모드로 증권사에 실제 주문이 전송됩니다`
    : undefined;

  const statusClass = status ? styles[`status-${status}`] : "";

  return (
    <div
      className={`${styles.node} ${styles[`category-${d.category}`]} ${statusClass} ${selected ? styles.selected : ""}${bypassed ? ` ${styles.bypassed}` : ""}${orderPlacing ? ` ${styles.orderPlacing}` : ""}`}
      title={
        bypassed
          ? "우회 중 — 실행 시 입력을 그대로 통과시킵니다"
          : orderTitle
      }
    >
      {showTarget && (
        <Handle type="target" position={Position.Left} className={styles.handle} />
      )}
      {d.category === "meta" &&
        ROLE_HANDLES.map((role, i) => {
          const top = `${(100 * (i + 1)) / (ROLE_HANDLES.length + 1)}%`;
          return (
            <Handle
              key={role}
              id={role}
              type="target"
              position={Position.Left}
              className={styles.handle}
              style={{ top }}
              title={`${role} 역할 입력`}
            />
          );
        })}
      {d.category === "meta" &&
        ROLE_HANDLES.map((role, i) => (
          <span
            key={`label-${role}`}
            className={styles.roleLabel}
            style={{
              top: `calc(${(100 * (i + 1)) / (ROLE_HANDLES.length + 1)}% - 5px)`,
            }}
            aria-hidden
          >
            {role}
          </span>
        ))}
      {orderPlacing && (
        <div className={styles.orderBanner} aria-label="실주문 노드">
          ⚠ 실주문 · {String(d.params?.["mode"] ?? "")}
        </div>
      )}
      <div className={styles.label}>{d.label}</div>
      <div className={styles.type}>{d.type}</div>
      {showSource && (
        <Handle type="source" position={Position.Right} className={styles.handle} />
      )}
      {/* 우회 배지가 상태 배지 자리를 차지한다 — 우회 노드의 실행 상태
          (skipped)는 우회 사실 자체로 이미 설명되므로 겹쳐 달지 않는다. */}
      {bypassed && (
        <span
          className={styles.bypassBadge}
          title="우회 중 — 실행 시 입력을 그대로 통과시킵니다"
          aria-label="우회 중"
        >
          ⤳
        </span>
      )}
      {!bypassed && status && status !== "pending" && (
        <span className={`${styles.statusBadge} ${styles[`status-${status}`]}`}>
          <StatusGlyph status={status} />
        </span>
      )}
      {d.warning && (
        <span className={styles.warnBadge} title={d.warning}>
          !
        </span>
      )}
      {status === "done" && typeof d.rowCount === "number" && (
        <span
          className={`${styles.rowBadge} ${d.rowCount === 0 ? styles.rowBadgeZero : ""}`}
          title={`이 노드를 통과한 종목 ${d.rowCount}건`}
        >
          {d.rowCount}건
        </span>
      )}
    </div>
  );
}

function StatusGlyph({ status }: { status: NodeRunStatus }) {
  switch (status) {
    case "running":
      return <span className={styles.spinner} />;
    case "done":
      return <span>✓</span>;
    case "error":
      return <span>✗</span>;
    case "cancelled":
      return <span>—</span>;
    case "skipped":
      return <span title="백테스트 전용 입력 — top-level 실행 생략">⤼</span>;
    default:
      return null;
  }
}
