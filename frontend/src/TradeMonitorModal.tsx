/** 거래·노드 카운트 표 — 라이브 스트림과 과거 런 재열람이 공유하는 표 컴포넌트.
 *
 *  구 TradeMonitorModal(모달 껍데기)은 통합 이력 모달(RunHistoryModal)로
 *  흡수됨 (.scratch/history-monitor-merge/issues/02). 이 파일은 표 렌더링만
 *  담당하고, 라이브 상태 영속(trade-monitor-state.ts)은 무변경.
 */

import { useMemo, type ReactNode } from "react";
import type { Node, Edge } from "@xyflow/react";

import { downloadCsv, timestampSlug, toCsv } from "./csv";
import styles from "./TradeMonitorModal.module.css";
import { useTableSort, type TableSort } from "./table-sort";
import type {
  DailyNodeCountsEntry,
  NodeMeta,
  TradeRow,
} from "./types";

/** 정렬 가능한 헤더 셀 — 라벨 + ▲/▼ + aria-sort (table-sort.ts).
 *  RunHistoryModal의 표들도 같은 헤더를 쓰므로 export 한다. */
export function SortableTh<T extends object>({
  sort,
  column,
  className,
  children,
}: {
  sort: TableSort<T>;
  column: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <th
      className={className ? `${className} ${styles.sortable}` : styles.sortable}
      {...sort.headerProps(column)}
    >
      {children}
      <span className={styles.sortArrow}>{sort.indicator(column)}</span>
    </th>
  );
}

export function TradesTable({
  flattened,
}: {
  flattened: { nodeId: string; row: TradeRow }[];
}) {
  // 훅은 조기 반환보다 위 — 0건 안내는 그 아래에서.
  const rows = useMemo(() => flattened.map((f) => f.row), [flattened]);
  const sort = useTableSort(rows);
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
          <SortableTh sort={sort} column="date">
            날짜
          </SortableTh>
          <SortableTh sort={sort} column="action">
            액션
          </SortableTh>
          <SortableTh sort={sort} column="ticker">
            종목
          </SortableTh>
          <SortableTh sort={sort} column="price" className={styles.numCol}>
            가격
          </SortableTh>
          <SortableTh sort={sort} column="qty" className={styles.numCol}>
            수량
          </SortableTh>
          <SortableTh sort={sort} column="reason">
            사유
          </SortableTh>
        </tr>
      </thead>
      <tbody>
        {sort.rows.map((row, i) => (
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

/** 일별 노드 카운트 표 — 라이브(캔버스 토폴로지)와 과거 런(스펙 스냅샷
 *  토폴로지)이 같은 entries 형태({date, items})를 공유한다. */
export function CountsTable({
  entries,
  topologyNodes,
  topologyEdges,
  library,
  csvName = "node-counts",
}: {
  entries: DailyNodeCountsEntry[];
  topologyNodes: Node[];
  topologyEdges: Edge[];
  library: NodeMeta[];
  csvName?: string;
}) {
  // sub-pipeline 토폴로지 = entries에 등장한 노드들의 level 분석.
  const { levels, maxParallel, displayNameOf } = useMemo(
    () => analyzeTopology(topologyNodes, topologyEdges, library, entries),
    [topologyNodes, topologyEdges, library, entries],
  );
  // CSV 다운로드용 — 병렬 노드를 flat columns로 펼침.
  const flatNodeIds = useMemo(
    () => levels.flatMap((lg) => lg.nodeIds),
    [levels],
  );
  // 정렬용 flat 행: {date, <node_id>: count, ...}. 렌더도 이 행에서 읽는다.
  const flatRows = useMemo(
    () =>
      entries.map((entry) => {
        const row: Record<string, unknown> = { date: entry.date };
        for (const it of entry.items) row[it.node_id] = it.count;
        return row;
      }),
    [entries],
  );
  const sort = useTableSort(flatRows);

  if (entries.length === 0) {
    return (
      <p className={styles.empty}>
        노드 카운트 기록이 없습니다. (라이브: Trade 노드 실행 시작 후 표시 /
        과거 런: 기능 추가 이전 런에는 기록이 없습니다)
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
  const onDownload = () => {
    const header: string[] = ["영업일", ...flatNodeIds.map(displayNameOf)];
    const dataRows = entries.map((entry) => {
      const counts = new Map<string, number>();
      for (const it of entry.items) counts.set(it.node_id, it.count);
      return [entry.date, ...flatNodeIds.map((nid) => counts.get(nid) ?? null)];
    });
    const csv = toCsv([header, ...dataRows]);
    downloadCsv(`${csvName}-${timestampSlug()}.csv`, csv);
  };

  return (
    <>
    <div className={styles.tableToolbar}>
      <button
        type="button"
        className={styles.csvButton}
        onClick={onDownload}
        title="CSV 다운로드"
      >
        📥 CSV 다운로드
      </button>
    </div>
    <table className={styles.countsTable}>
      <thead>
        <tr>
          <SortableTh sort={sort} column="date">
            영업일
          </SortableTh>
          {levels.map((lg) =>
            // 병렬 level은 셀 하나에 여러 노드라 정렬 기준이 없다 → 헤더 그대로.
            lg.nodeIds.length === 1 ? (
              <SortableTh key={lg.level} sort={sort} column={lg.nodeIds[0]}>
                {displayNameOf(lg.nodeIds[0])}
              </SortableTh>
            ) : (
              <th key={lg.level}>{`L${lg.level} · ${lg.nodeIds.length} 병렬`}</th>
            ),
          )}
        </tr>
      </thead>
      <tbody>
        {sort.rows.map((row) => {
          const countsById = new Map<string, number>();
          for (const nid of flatNodeIds) {
            const v = row[nid];
            if (typeof v === "number") countsById.set(nid, v);
          }
          return (
            <tr key={String(row.date)}>
              <td className={styles.dateCol}>{String(row.date)}</td>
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
 * sub-pipeline 토폴로지 분석: entries에 등장한 노드들 → level 할당.
 * level = source(in-degree 0)로부터의 최대 거리.
 * 같은 level은 결정적 순서(node_id sort).
 *
 * topologyNodes/Edges는 라이브=현재 캔버스, 과거 런=스펙 스냅샷에서 합성한
 * React Flow 노드 (pipelineSpecToCanvas 재사용) — 둘 다 data.label을 가진다.
 */
function analyzeTopology(
  topologyNodes: Node[],
  topologyEdges: Edge[],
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

  // edges 중 sub-pipeline 노드들 사이의 edges만.
  const subEdges = topologyEdges.filter(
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

  // display_name: 토폴로지 노드 label > library NodeMeta display_name > id.
  const labelById = new Map<string, string>();
  for (const n of topologyNodes) {
    const data = n.data as { label?: string; type?: string } | undefined;
    if (data?.label) labelById.set(String(n.id), data.label);
  }
  const displayByType = new Map<string, string>();
  for (const m of library) {
    if (m.display_name) displayByType.set(m.type, m.display_name);
  }
  const typeById = new Map<string, string>();
  for (const n of topologyNodes) {
    const data = n.data as { type?: string } | undefined;
    typeById.set(String(n.id), String(data?.type ?? n.type ?? ""));
  }

  function displayNameOf(id: string): string {
    return (
      labelById.get(id) ??
      displayByType.get(typeById.get(id) ?? "") ??
      typeById.get(id) ??
      id
    );
  }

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
