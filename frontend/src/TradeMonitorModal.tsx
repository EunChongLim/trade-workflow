import { useEffect, useMemo, useRef, useState } from "react";
import type { Node, Edge } from "@xyflow/react";

import { downloadCsv, timestampSlug, toCsv } from "./csv";
import styles from "./TradeMonitorModal.module.css";
import type {
  DailyNodeCountsEntry,
  NodeMeta,
  TradeRow,
} from "./types";

export interface TradeMonitorModalProps {
  open: boolean;
  onClose: () => void;
  /** 노드별 누적 거래 행 (App 상태). */
  partialTrades: Record<string, TradeRow[]>;
  /** Trade 노드별 누적 영업일 카운트 entry. */
  dailyNodeCounts: Record<string, DailyNodeCountsEntry[]>;
  /** 캔버스 nodes/edges — sub-pipeline 토폴로지 분석용. data는 CanvasNodeData
   *  형태(label/type 등) 라고 가정하지만 prop은 React Flow의 일반 Node 받음. */
  canvasNodes: Node[];
  canvasEdges: Edge[];
  /** NodeMeta library — type → display_name 매핑. */
  library: NodeMeta[];
  /** 이 모달이 보여주는 캔버스 키 (스펙 §3 투명화). */
  workspaceKey: string;
  /** 그 캔버스의 마지막 실행 완료 시각 (ISO) — 실행 전 null. */
  lastRunAt: string | null;
}

type Tab = "trades" | "counts";

export function TradeMonitorModal({
  open,
  onClose,
  partialTrades,
  dailyNodeCounts,
  canvasNodes,
  canvasEdges,
  library,
  workspaceKey,
  lastRunAt,
}: TradeMonitorModalProps) {
  const [tab, setTab] = useState<Tab>("trades");
  const bodyRef = useRef<HTMLDivElement | null>(null);

  // 거래 탭 — 모든 노드의 거래를 append 순서 유지 결합.
  const flattened = useMemo<{ nodeId: string; row: TradeRow }[]>(() => {
    const out: { nodeId: string; row: TradeRow }[] = [];
    for (const [nodeId, rows] of Object.entries(partialTrades)) {
      for (const row of rows) {
        out.push({ nodeId, row });
      }
    }
    return out;
  }, [partialTrades]);

  // 새 행이 들어오면 표 아래쪽으로 자동 스크롤 (거래 탭).
  useEffect(() => {
    if (!open || tab !== "trades") return;
    const el = bodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [flattened.length, open, tab]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label="Trade Monitor"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <span className={styles.title}>
            Trade Monitor
            <span className={styles.scopeLabel}>
              {workspaceKey}
              {lastRunAt
                ? ` — 마지막 실행 ${new Date(lastRunAt).toLocaleString()}`
                : " — 실행 기록 없음"}
            </span>
          </span>
          <div className={styles.tabs} role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "trades"}
              className={`${styles.tab} ${tab === "trades" ? styles.tabActive : ""}`}
              onClick={() => setTab("trades")}
            >
              거래 ({flattened.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "counts"}
              className={`${styles.tab} ${tab === "counts" ? styles.tabActive : ""}`}
              onClick={() => setTab("counts")}
            >
              노드 카운트
            </button>
          </div>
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

        <div className={styles.body} ref={bodyRef}>
          {tab === "trades" ? (
            <TradesTable flattened={flattened} />
          ) : (
            <CountsTable
              dailyNodeCounts={dailyNodeCounts}
              canvasNodes={canvasNodes}
              canvasEdges={canvasEdges}
              library={library}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function TradesTable({
  flattened,
}: {
  flattened: { nodeId: string; row: TradeRow }[];
}) {
  if (flattened.length === 0) {
    return (
      <p className={styles.empty}>
        진행 중 거래가 아직 없습니다. Trade 노드 실행이 시작되면 이곳에 체결된
        진입/청산이 점진적으로 표시됩니다.
      </p>
    );
  }
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th>#</th>
          <th>날짜</th>
          <th>액션</th>
          <th>종목</th>
          <th className={styles.numCol}>가격</th>
          <th className={styles.numCol}>수량</th>
          <th>사유</th>
        </tr>
      </thead>
      <tbody>
        {flattened.map(({ row }, i) => (
          <tr key={i} className={actionRowClass(row.action)}>
            <td className={styles.muted}>{i + 1}</td>
            <td>{row.date}</td>
            <td>
              <span className={actionBadgeClass(row.action)}>{row.action}</span>
            </td>
            <td>
              {row.ticker}
              {row.name ? (
                <span className={styles.muted}> · {row.name}</span>
              ) : null}
            </td>
            <td className={styles.numCol}>{row.price.toLocaleString()}</td>
            <td className={styles.numCol}>{row.qty}</td>
            <td className={styles.muted}>{row.reason ?? ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface LevelGroup {
  level: number;
  nodeIds: string[]; // 같은 level 내 결정적 순서
}

function CountsTable({
  dailyNodeCounts,
  canvasNodes,
  canvasEdges,
  library,
}: {
  dailyNodeCounts: Record<string, DailyNodeCountsEntry[]>;
  canvasNodes: Node[];
  canvasEdges: Edge[];
  library: NodeMeta[];
}) {
  // 1개 Trade 노드 가정 (Phase 2 = 단일 활성 스펙). 여러 Trade가 동시 실행되면
  // 첫 번째 만 표시 — 후속 슬라이스에서 노드 selector 추가 가능.
  const tradeNodeIds = Object.keys(dailyNodeCounts);
  const tradeNodeId = tradeNodeIds[0] ?? "";
  const entries = useMemo(
    () => (tradeNodeId ? (dailyNodeCounts[tradeNodeId] ?? []) : []),
    [tradeNodeId, dailyNodeCounts],
  );

  // sub-pipeline 토폴로지 = Trade 노드의 ancestors (캔버스 edges로 추적).
  const { levels, maxParallel, displayNameOf } = useMemo(
    () =>
      analyzeTopology(tradeNodeId, canvasNodes, canvasEdges, library, entries),
    [tradeNodeId, canvasNodes, canvasEdges, library, entries],
  );
  // CSV 다운로드용 — 병렬 노드를 flat columns로 펼침.
  const flatNodeIds = useMemo(
    () => levels.flatMap((lg) => lg.nodeIds),
    [levels],
  );

  if (tradeNodeIds.length === 0) {
    return (
      <p className={styles.empty}>
        진행 중 노드 카운트가 아직 없습니다. Trade 노드 실행이 시작되면
        영업일별로 sub-pipeline 단계별 통과 행 수가 표시됩니다.
      </p>
    );
  }
  if (levels.length === 0) {
    return (
      <p className={styles.empty}>
        sub-pipeline 노드를 찾을 수 없습니다 (Trade 노드 위의 노드가 있어야
        합니다).
      </p>
    );
  }

  void maxParallel; // rowspan 모델 폐기 — NodeStack이 한 cell 안에서 수직 분할
  const csvDisabled = entries.length === 0;
  const onDownload = () => {
    const header: string[] = ["영업일", ...flatNodeIds.map(displayNameOf)];
    const dataRows = entries.map((entry) => {
      const counts = new Map<string, number>();
      for (const it of entry.items) counts.set(it.node_id, it.count);
      return [entry.date, ...flatNodeIds.map((nid) => counts.get(nid) ?? null)];
    });
    const csv = toCsv([header, ...dataRows]);
    downloadCsv(`trade-monitor-counts-${timestampSlug()}.csv`, csv);
  };

  return (
    <>
    <div className={styles.tableToolbar}>
      <button
        type="button"
        className={styles.csvButton}
        onClick={onDownload}
        disabled={csvDisabled}
        title="CSV 다운로드"
      >
        📥 CSV 다운로드
      </button>
    </div>
    <table className={styles.countsTable}>
      <thead>
        <tr>
          <th>영업일</th>
          {levels.map((lg) => (
            <th key={lg.level}>
              {lg.nodeIds.length === 1
                ? displayNameOf(lg.nodeIds[0])
                : `L${lg.level} · ${lg.nodeIds.length} 병렬`}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {entries.map((entry) => {
          const countsById = new Map<string, number>();
          for (const it of entry.items) countsById.set(it.node_id, it.count);
          return (
            <tr key={entry.date}>
              <td className={styles.dateCol}>{entry.date}</td>
              {levels.map((lg) => (
                <td key={lg.level}>
                  {lg.nodeIds.length === 1 ? (
                    <span className={styles.numMono}>
                      {countsById.get(lg.nodeIds[0]) ?? "—"}
                    </span>
                  ) : (
                    <NodeStack
                      nodeIds={lg.nodeIds}
                      countsById={countsById}
                      displayNameOf={displayNameOf}
                    />
                  )}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
    </>
  );
}

function NodeStack({
  nodeIds,
  countsById,
  displayNameOf,
}: {
  nodeIds: string[];
  countsById: Map<string, number>;
  displayNameOf: (id: string) => string;
}) {
  return (
    <div className={styles.nodeStack}>
      {nodeIds.map((nid) => (
        <div key={nid} className={styles.nodeStackRow} title={nid}>
          <span className={styles.muted}>{displayNameOf(nid)}:</span>{" "}
          <span className={styles.numMono}>{countsById.get(nid) ?? "—"}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * sub-pipeline 토폴로지 분석: Trade 노드의 ancestors → level 할당.
 * level = source(in-degree 0)로부터의 최대 거리.
 * 같은 level은 결정적 순서(node_id sort).
 *
 * entries에 나타나는 노드만 sub-pipeline으로 간주 (안전 폴백: canvas
 * ancestors와 교집합).
 */
function analyzeTopology(
  tradeNodeId: string,
  canvasNodes: Node[],
  canvasEdges: Edge[],
  library: NodeMeta[],
  entries: DailyNodeCountsEntry[],
): {
  levels: LevelGroup[];
  maxParallel: number;
  displayNameOf: (id: string) => string;
} {
  // entries의 union이 가장 신뢰 가능한 sub-pipeline 노드 집합 (실제 실행됨).
  const presentIds = new Set<string>();
  for (const e of entries) {
    for (const it of e.items) presentIds.add(it.node_id);
  }
  if (presentIds.size === 0) {
    return { levels: [], maxParallel: 1, displayNameOf: (id) => id };
  }

  // canvas edges 중 sub-pipeline 노드들 사이의 edges만.
  const subEdges = canvasEdges.filter(
    (e) => presentIds.has(String(e.source)) && presentIds.has(String(e.target)),
  );
  const incoming = new Map<string, string[]>();
  for (const id of presentIds) incoming.set(id, []);
  for (const e of subEdges) {
    incoming.get(String(e.target))?.push(String(e.source));
  }

  // 위상정렬 — Kahn's algorithm 기반 level 계산.
  const level = new Map<string, number>();
  const queue: string[] = [];
  for (const id of presentIds) {
    if ((incoming.get(id) ?? []).length === 0) {
      level.set(id, 0);
      queue.push(id);
    }
  }
  const adj = new Map<string, string[]>();
  for (const id of presentIds) adj.set(id, []);
  for (const e of subEdges) {
    adj.get(String(e.source))?.push(String(e.target));
  }
  while (queue.length > 0) {
    const u = queue.shift()!;
    for (const v of adj.get(u) ?? []) {
      const cur = level.get(v) ?? 0;
      const nv = (level.get(u) ?? 0) + 1;
      if (nv > cur) level.set(v, nv);
      const allParentsAssigned = (incoming.get(v) ?? []).every((p) =>
        level.has(p),
      );
      if (allParentsAssigned && !queue.includes(v)) queue.push(v);
    }
  }
  for (const id of presentIds) if (!level.has(id)) level.set(id, 0);

  const byLevel = new Map<number, string[]>();
  for (const [id, lv] of level.entries()) {
    if (!byLevel.has(lv)) byLevel.set(lv, []);
    byLevel.get(lv)!.push(id);
  }
  const levels: LevelGroup[] = Array.from(byLevel.entries())
    .sort(([a], [b]) => a - b)
    .map(([lv, ids]) => ({ level: lv, nodeIds: [...ids].sort() }));

  const maxParallel = Math.max(1, ...levels.map((lg) => lg.nodeIds.length));

  // display_name: 캔버스 노드 label > library NodeMeta display_name > id.
  const labelById = new Map<string, string>();
  for (const n of canvasNodes) {
    const data = n.data as { label?: string } | undefined;
    if (data?.label) labelById.set(String(n.id), data.label);
  }
  const displayByType = new Map<string, string>();
  for (const m of library) {
    if (m.display_name) displayByType.set(m.type, m.display_name);
  }
  const typeById = new Map<string, string>();
  for (const n of canvasNodes) typeById.set(String(n.id), String(n.type));

  function displayNameOf(id: string): string {
    return (
      labelById.get(id) ??
      displayByType.get(typeById.get(id) ?? "") ??
      typeById.get(id) ??
      id
    );
  }

  // 사용하지 않는 변수 경고 회피 — tradeNodeId는 entries 키로 이미 의미함.
  void tradeNodeId;

  return { levels, maxParallel, displayNameOf };
}

function actionBadgeClass(action: TradeRow["action"]): string {
  if (action === "진입") return `${styles.badge} ${styles.badgeEnter}`;
  if (action === "청산") return `${styles.badge} ${styles.badgeExit}`;
  return `${styles.badge} ${styles.badgeSkip}`;
}

function actionRowClass(action: TradeRow["action"]): string {
  return action === "진입_skip" ? styles.rowSkip : "";
}
