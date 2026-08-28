/** 실행 이력 · 모니터 통합 모달 (.scratch/history-monitor-merge/issues/02).
 *
 *  - 목록: 캔버스 실행 스트림(진행 중/마지막) 고정 카드 + 캔버스 키 이력
 *  - 실행 스트림: 거래/노드 카운트 (기존 Trade Monitor — 상태 영속 무변경)
 *  - 과거 런: 메트릭 / 거래(전량) / 노드 카운트 / 플로우(스펙 스냅샷) 탭
 *  - 비교: 목록에서 **정확히 2개**를 고르면 A/B 비교 화면
 *    (.scratch/product-benchmark/issues/08 — 이 저장소의 모든 결론이 두 런의
 *    대조였는데 나란히 볼 화면이 없었다. 상세 API를 두 번 부를 뿐 백엔드 무변경)
 *
 *  재실행 시 라이브 슬롯이 덮여도 런별 데이터는 이력에서 재열람된다.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ReactFlow, ReactFlowProvider } from "@xyflow/react";
import type { Node, Edge } from "@xyflow/react";

import {
  getRunRecord,
  listRunHistory,
  type RunHistoryItem,
  type RunRecordDetail,
} from "./api";
import { BacktestMetricsView } from "./BacktestMetricsView";
import {
  formatNumber,
  formatPeriod,
  formatPoints,
  isLegacyMetrics,
  overfitWarnings,
} from "./backtest-metrics";
import { CanvasNode } from "./CanvasNode";
import { downloadCsv, timestampSlug, toCsv } from "./csv";
import { LoadFailure } from "./LoadFailure";
import { useModalChrome } from "./modal-chrome";
import { pipelineSpecToCanvas } from "./pipeline-spec";
import {
  flattenPartialTrades,
  toggleCompareSelection,
  tradeTableColumns,
} from "./run-detail";
import { RunCompareView } from "./RunCompareView";
import styles from "./RunHistoryModal.module.css";
import { SortableTh } from "./SortableTh";
import { useTableSort } from "./table-sort";
import { CountsTable, TradesTable } from "./TradeMonitorModal";
import type {
  DailyNodeCountsEntry,
  NodeMeta,
  PipelineSpec,
  TradeRow,
} from "./types";

export interface RunHistoryModalProps {
  open: boolean;
  onClose: () => void;
  /** 이 모달이 보여주는 캔버스 키 (캔버스 스코프화 투명화 규약). */
  workspaceKey: string;
  /** 캔버스 실행 스트림 데이터 — 기존 Trade Monitor 상태 (App 소유, 영속 무변경).
   *
   *  **이름을 고친 이유** (UI/UX 감사 마찰 #9): 이 데이터는 `📡 라이브
   *  모니터`라는 이름을 달고 있었지만 실제로는 **이 브라우저에서 캔버스
   *  [실행]으로 돌린 파이프라인의 거래 스트림**이다. `/ws/pipeline` 실행
   *  경로에만 progress sink가 붙기 때문에, 무인 EOD 스케줄러가 낸 실주문은
   *  여기 **영원히 뜨지 않는다**. 자동매매 운영자가 "어제 봇이 뭘 했나"를
   *  찾아 들어와 백테스트 시뮬 체결을 실거래로 읽을 자리였다. */
  running: boolean;
  lastRunAt: string | null;
  partialTrades: Record<string, TradeRow[]>;
  dailyNodeCounts: Record<string, DailyNodeCountsEntry[]>;
  canvasNodes: Node[];
  canvasEdges: Edge[];
  library: NodeMeta[];
}

type LiveTab = "trades" | "counts";
type DetailTab = "metrics" | "trades" | "counts" | "flow";

/** 목록 조회의 상태 — **"못 읽었다"와 "없다"는 다른 값이다** (감사 F-12).
 *
 *  이전에는 목록이 그냥 `RunHistoryItem[]`이라 조회가 실패해도 빈 배열이었고,
 *  화면이 `이력 로드 실패: HTTP 502`와 `이 캔버스의 실행 기록이 없습니다.`를
 *  **동시에** 주장했다. 백엔드가 죽었을 뿐인데 "이 캔버스는 한 번도 안 돌렸다"로
 *  읽히는 자리였다 — `AutotradeModal`이 먼저 겪고 타입으로 막은 문제다. */
type ListState =
  | { state: "loading" }
  | { state: "ok"; value: RunHistoryItem[] }
  | { state: "error"; message: string };

const LIST_LOADING = { state: "loading" } as const;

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
  running,
  lastRunAt,
  partialTrades,
  dailyNodeCounts,
  canvasNodes,
  canvasEdges,
  library,
}: RunHistoryModalProps) {
  const [list, setList] = useState<ListState>(LIST_LOADING);
  /** 목록이 아니라 **조작**(런 상세 열기·비교)의 실패. 자리를 나눠 둔다. */
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [detail, setDetail] = useState<RunRecordDetail | null>(null);
  const [liveView, setLiveView] = useState(false);
  const [liveTab, setLiveTab] = useState<LiveTab>("trades");
  const [detailTab, setDetailTab] = useState<DetailTab>("metrics");
  // 비교 — 선택은 목록의 상태(최대 2), compare는 조회 완료된 두 런 상세.
  const [selected, setSelected] = useState<string[]>([]);
  const [compare, setCompare] = useState<[RunRecordDetail, RunRecordDetail] | null>(
    null,
  );
  const [comparing, setComparing] = useState(false);

  // WorkspaceMenu 관례 — setState는 fetch 완료 시점에만 (cancelled 가드).
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    listRunHistory(workspaceKey)
      .then((rows) => {
        if (cancelled) return;
        setList({ state: "ok", value: rows });
        setError(null);
        setDetail(null); // 목록 새로고침 = 상세 열람 종료 (캔버스 전환 잔존 방지)
        setLiveView(false);
        // 다른 캔버스의 런을 고른 채로 남으면 "무엇과 무엇을 비교 중인가"가
        // 흐려진다 — 캔버스 스코프화 규약대로 선택도 함께 비운다.
        setSelected([]);
        setCompare(null);
      })
      .catch((e: Error) => {
        if (!cancelled) setList({ state: "error", message: e.message });
      });
    return () => {
      cancelled = true;
      // 다음 열림은 다시 "아직 모른다"에서 시작한다 — 옛 목록이 새 캔버스의
      // 이력인 척하거나, 실패가 "기록 없음"으로 굳는 것을 막는다.
      setList(LIST_LOADING);
    };
  }, [open, workspaceKey]);

  // Esc 닫기 + 포커스 트랩 + 포커스 복원 — 다른 모달과 같은 공용 한 벌.
  // 이 모달만 `role=dialog`조차 없어 스크린리더가 모달로 인지하지 못했다 (F-2).
  useModalChrome({ open, onClose, dialogRef });

  const openDetail = useCallback((runId: string) => {
    setError(null);
    getRunRecord(runId)
      .then((d) => {
        setDetail(d);
        setDetailTab("metrics");
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  /** 선택한 2개 런의 상세를 **기존 상세 API를 두 번 불러** 가져온다.
   *  (비교 전용 엔드포인트를 새로 만들 이유가 없다 — 이슈 08 C) */
  const openCompare = useCallback(() => {
    if (selected.length !== 2) return;
    setError(null);
    setComparing(true);
    Promise.all([getRunRecord(selected[0]), getRunRecord(selected[1])])
      .then(([a, b]) => setCompare([a, b]))
      .catch((e: Error) => setError(e.message))
      .finally(() => setComparing(false));
  }, [selected]);

  const liveFlattened = useMemo(
    () => flattenPartialTrades(partialTrades),
    [partialTrades],
  );
  // 1개 Trade 노드 가정 (Phase 2 = 단일 활성 스펙) — 첫 Trade의 entries.
  const liveCountEntries = useMemo(() => {
    const first = Object.keys(dailyNodeCounts)[0];
    return first ? (dailyNodeCounts[first] ?? []) : [];
  }, [dailyNodeCounts]);

  // 과거 런 — 스펙 스냅샷 → RF 노드/엣지 합성 (플로우 탭 + 카운트 토폴로지 공용)
  const detailFlow = useMemo(() => {
    if (!detail || detail.spec_nodes.length === 0) return null;
    const spec = {
      nodes: detail.spec_nodes,
      edges: detail.spec_edges.map((e) => ({
        source: e.source,
        target: e.target,
      })),
    } as PipelineSpec;
    return pipelineSpecToCanvas(spec, library);
  }, [detail, library]);

  if (!open) return null;

  const items = list.state === "ok" ? list.value : [];
  const detailSummary = detail?.trade_summaries[0];
  const detailMetricsRows = detailSummary
    ? [
        {
          metrics: detailSummary.metrics,
          equity_curve: detailSummary.equity_curve,
          capital_curve: detailSummary.capital_curve,
        } as Record<string, unknown>,
      ]
    : [];
  const detailTrades =
    (detailSummary?.trades as Array<Record<string, unknown>> | undefined) ?? [];
  const detailCountEntries =
    (detailSummary?.daily_node_counts as DailyNodeCountsEntry[] | undefined) ??
    [];

  return (
    <div className={styles.overlay} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className={`${styles.panel}${compare ? ` ${styles.panelWide}` : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label="실행 이력 · 모니터"
        onClick={(e) => e.stopPropagation()}
      >
        <div className={styles.header}>
          <h2 className={styles.title}>
            🕘 실행 이력 · 모니터 — <code>{workspaceKey}</code>
          </h2>
          <button
            type="button"
            className={styles.close}
            onClick={onClose}
            aria-label="닫기"
            title="닫기 (Esc)"
          >
            ✕
          </button>
        </div>

        {/* 목록이 아니라 **조작**(런 상세·비교)의 실패 — 목록 실패는 아래
            목록 자리에서 말한다. 둘을 섞으면 무엇이 실패했는지 흐려진다. */}
        {error && <LoadFailure what="런 상세" message={error} />}

        {compare ? (
          <div className={styles.detail}>
            <div className={styles.detailBar}>
              <button
                type="button"
                className={styles.back}
                onClick={() => setCompare(null)}
              >
                ← 목록
              </button>
              <span className={styles.pastBadge}>
                런 A/B 비교 · {fmtAt(compare[0].at)} vs {fmtAt(compare[1].at)}
              </span>
            </div>
            <RunCompareView a={compare[0]} b={compare[1]} library={library} />
          </div>
        ) : liveView ? (
          <div className={styles.detail}>
            <div className={styles.detailBar}>
              <button
                type="button"
                className={styles.back}
                onClick={() => setLiveView(false)}
              >
                ← 목록
              </button>
              <span className={running ? styles.liveBadge : styles.pastBadge}>
                {running
                  ? "🔴 실행 중 — 캔버스 실행 스트림"
                  : lastRunAt
                    ? `마지막 캔버스 실행 · ${fmtAt(lastRunAt)}`
                    : "캔버스 실행 기록 없음"}
              </span>
              <div className={styles.tabs}>
                <TabButton
                  active={liveTab === "trades"}
                  onClick={() => setLiveTab("trades")}
                >
                  거래 ({liveFlattened.length})
                </TabButton>
                <TabButton
                  active={liveTab === "counts"}
                  onClick={() => setLiveTab("counts")}
                >
                  노드 카운트
                </TabButton>
              </div>
            </div>
            <p className={styles.streamNote}>
              여기 쌓이는 것은 <strong>이 캔버스에서 [실행]으로 돌린
              파이프라인</strong>의 거래입니다 — Trade 노드가{" "}
              <code>백테스트</code>면 시뮬레이션 체결입니다.{" "}
              <strong>자동매매(무인 EOD)가 낸 실주문은 여기에 뜨지 않습니다</strong>{" "}
              — 실주문 원장은 헤더의 <code>📡 자동매매</code>에 있습니다.
            </p>
            {liveTab === "trades" ? (
              <TradesTable flattened={liveFlattened} />
            ) : (
              <CountsTable
                entries={liveCountEntries}
                topologyNodes={canvasNodes}
                topologyEdges={canvasEdges}
                library={library}
                csvName="trade-monitor-counts"
              />
            )}
          </div>
        ) : detail ? (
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
                {detail.reference_time
                  ? ` · 기준일 ${detail.reference_time}`
                  : ""}
              </span>
              <div className={styles.tabs}>
                <TabButton
                  active={detailTab === "metrics"}
                  onClick={() => setDetailTab("metrics")}
                >
                  메트릭
                </TabButton>
                <TabButton
                  active={detailTab === "trades"}
                  onClick={() => setDetailTab("trades")}
                >
                  거래 ({detailTrades.length})
                </TabButton>
                <TabButton
                  active={detailTab === "counts"}
                  onClick={() => setDetailTab("counts")}
                >
                  노드 카운트
                </TabButton>
                <TabButton
                  active={detailTab === "flow"}
                  onClick={() => setDetailTab("flow")}
                >
                  플로우
                </TabButton>
              </div>
            </div>

            {detailTab === "metrics" &&
              (detailSummary ? (
                detailTrades.length === 0 ? (
                  <p className={styles.empty}>
                    체결된 거래가 없는 런이라 성과 메트릭이 없습니다 — [노드
                    카운트] 탭에서 발굴→타점 funnel로 원인을 확인해 보세요.
                  </p>
                ) : (
                  <BacktestMetricsView rows={detailMetricsRows} />
                )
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
              ))}
            {detailTab === "trades" && (
              <HistoricalTradesTable trades={detailTrades} runId={detail.run_id} />
            )}
            {detailTab === "counts" && (
              <CountsTable
                entries={detailCountEntries}
                topologyNodes={detailFlow?.nodes ?? []}
                topologyEdges={detailFlow?.edges ?? []}
                library={library}
                csvName={`run-${detail.run_id}-counts`}
              />
            )}
            {detailTab === "flow" &&
              (detailFlow ? (
                <div className={styles.flowBox}>
                  <ReactFlowProvider>
                    <ReactFlow
                      nodes={detailFlow.nodes}
                      edges={detailFlow.edges}
                      nodeTypes={{ swingNode: CanvasNode }}
                      fitView
                      nodesDraggable={false}
                      nodesConnectable={false}
                      elementsSelectable={false}
                      zoomOnScroll={false}
                      panOnDrag
                    />
                  </ReactFlowProvider>
                  <p className={styles.specNote}>
                    이 런이 실행된 시점의 스펙 스냅샷 (현재 캔버스와 다를 수
                    있음)
                  </p>
                </div>
              ) : (
                <p className={styles.empty}>
                  스펙 스냅샷이 없는 런입니다 (기능 추가 이전 런).
                </p>
              ))}
          </div>
        ) : (
          <>
            <button
              type="button"
              className={styles.liveCard}
              onClick={() => setLiveView(true)}
            >
              <span className={styles.liveCardLabel}>
                {running
                  ? "🔴 실행 중 — 캔버스 실행 스트림"
                  : "▶ 캔버스 실행 스트림"}
              </span>
              <span className={styles.liveCardMeta}>
                거래 {liveFlattened.length}건
                {lastRunAt && !running
                  ? ` · 마지막 실행 ${fmtAt(lastRunAt)}`
                  : ""}
                {" · "}
                <span className={styles.liveCardCaveat}>
                  자동매매 실주문 아님
                </span>
              </span>
            </button>
            {list.state === "error" ? (
              // 실패를 "기록 없음"으로 옮겨 적지 않는다 (F-12) — 이 캔버스에
              // 런이 있는지 없는지는 **여전히 모르는 상태**다.
              <LoadFailure what="실행 이력" message={list.message} />
            ) : list.state === "loading" ? (
              <p className={styles.empty}>실행 이력을 불러오는 중…</p>
            ) : items.length === 0 ? (
              <p className={styles.empty}>
                이 캔버스의 실행 기록이 없습니다. 백테스트를 실행하면 여기에
                쌓입니다.
              </p>
            ) : (
              <>
              <div className={styles.compareBar}>
                <button
                  type="button"
                  className={styles.compareButton}
                  disabled={selected.length !== 2 || comparing}
                  onClick={openCompare}
                >
                  {comparing ? "불러오는 중…" : `⚖ 비교 (${selected.length}/2)`}
                </button>
                <span className={styles.compareHint}>
                  두 런을 골라 지표·자본곡선·진단·거래 종목·<strong>스펙 diff</strong>를
                  나란히 봅니다. 3개째를 고르면 가장 먼저 고른 런이 풀립니다.
                </span>
              </div>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th title="비교할 런 2개를 고릅니다">비교</th>
                    <th title="이 캔버스에서 몇 번째 백테스트인가 — 같은 구간에서 시도를 거듭할수록 '좋은 결과'가 우연일 확률도 올라갑니다">
                      #
                    </th>
                    <th>시각</th>
                    <th>기준일</th>
                    <th title="이 런의 백테스트 구간 (start ~ end) — 기간이 다르면 수익률을 나란히 비교할 수 없습니다">
                      백테스트 기간
                    </th>
                    <th>수익률</th>
                    <th>CAGR</th>
                    <th title="초과 CAGR — 전략 CAGR − 코스피 CAGR">
                      코스피 대비
                    </th>
                    <th>MDD</th>
                    <th>샤프</th>
                    <th>승률</th>
                    <th>거래</th>
                    <th title="표본 부족·비현실적 샤프·in-sample 반복 — 세어줄 뿐 아무것도 막지 않습니다. 마우스를 올리면 내용이 보입니다">
                      경고
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it) => (
                    <tr
                      key={it.run_id}
                      className={styles.row}
                      onClick={() => openDetail(it.run_id)}
                      title="클릭하면 이 런의 메트릭·거래·노드 카운트·플로우를 다시 봅니다"
                    >
                      <td
                        className={styles.checkCell}
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="checkbox"
                          checked={selected.includes(it.run_id)}
                          onChange={() =>
                            setSelected((prev) =>
                              toggleCompareSelection(prev, it.run_id),
                            )
                          }
                          aria-label={`${fmtAt(it.at)} 런을 비교 대상으로 선택`}
                        />
                      </td>
                      <td className={styles.experimentIndex}>
                        {/* workspace ≠ origin = 이 캔버스의 대화에서 AI가 다른
                            캔버스(ai/*)에서 돌린 대리 실행 (이슈 09) — 순번은
                            그 캔버스의 것이라 대신 출처를 밝힌다. */}
                        {it.origin != null && it.origin !== it.workspace ? (
                          <span
                            title={`AI가 이 캔버스의 대화에서 시켜 ${it.workspace ?? "?"}에서 실행한 런`}
                          >
                            AI
                          </span>
                        ) : it.experiment_index > 0 ? (
                          it.experiment_index
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {fmtAt(it.at)}
                        {isLegacyMetrics(it.summary) && (
                          <span
                            className={styles.legacyBadge}
                            title="이 런의 지표는 옛 정의(청산일 산술합·실현 기준 MDD·기간 미정규화 샤프)로 계산됐습니다. 새 지표와 섞어 비교하지 마세요 — 다시 실행하면 새 지표가 붙습니다."
                          >
                            구버전 지표
                          </span>
                        )}
                      </td>
                      <td>{it.reference_time ?? "—"}</td>
                      <td className={styles.period}>
                        {formatPeriod(it.start_date, it.end_date)}
                      </td>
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
                      <td>{fmtPct(it.summary.cagr)}</td>
                      <td>{formatPoints(it.summary.excess_cagr)}</td>
                      <td>{fmtPct(it.summary.max_drawdown)}</td>
                      <td>{formatNumber(it.summary.sharpe_ratio)}</td>
                      <td>{fmtPct(it.summary.win_rate)}</td>
                      <td>{it.summary.trade_count ?? "—"}</td>
                      <td>
                        <WarningMarks item={it} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/** 목록 한 줄의 과최적화 경고 — 개수 + 툴팁 전문 (이슈 06 C).
 *
 *  목록은 여러 런을 나란히 훑는 자리라 배지를 전부 펼치면 행이 무너진다.
 *  세어주기만 하고(차단 없음) 내용은 툴팁·상세 패널이 맡는다.
 */
function WarningMarks({ item }: { item: RunHistoryItem }) {
  const warnings = overfitWarnings(item.summary, item.in_sample_repeat);
  if (warnings.length === 0) return <span className={styles.noWarn}>—</span>;
  return (
    <span
      className={styles.warnMark}
      title={warnings.map((w) => `⚠ ${w.label}\n${w.hint}`).join("\n\n")}
    >
      ⚠ {warnings.length}
    </span>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className={`${styles.tab}${active ? ` ${styles.tabActive}` : ""}`}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

/** 과거 런 거래 전량 테이블 — 동적 컬럼 + CSV. */
function HistoricalTradesTable({
  trades,
  runId,
}: {
  trades: Array<Record<string, unknown>>;
  runId: string;
}) {
  const columns = useMemo(() => tradeTableColumns(trades), [trades]);
  // 훅은 조기 반환보다 위. CSV는 원본(시간) 순서를 유지한다.
  const sort = useTableSort(trades);
  // "#"는 **원래(체결) 순서** 번호 — 정렬해도 "거래 #3"의 정체가 안 바뀐다.
  const seqOf = useMemo(
    () => new Map(trades.map((t, i) => [t, i + 1])),
    [trades],
  );
  if (trades.length === 0) {
    return (
      <p className={styles.empty}>이 런에는 체결된 거래가 없습니다.</p>
    );
  }
  const onDownload = () => {
    const rows = trades.map((t) =>
      columns.map((c) => {
        const v = t[c];
        if (v === null || v === undefined) return null;
        return typeof v === "number" ? v : String(v);
      }),
    );
    downloadCsv(
      `run-${runId}-trades-${timestampSlug()}.csv`,
      toCsv([columns, ...rows]),
    );
  };
  return (
    <>
      <div className={styles.tableToolbar}>
        <button type="button" className={styles.back} onClick={onDownload}>
          📥 CSV 다운로드
        </button>
      </div>
      <div className={styles.tradesScroll}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th title="체결 순서 번호 — 정렬해도 그대로">#</th>
              {columns.map((c) => (
                <SortableTh key={c} sort={sort} column={c}>
                  {c}
                </SortableTh>
              ))}
            </tr>
          </thead>
          <tbody>
            {sort.rows.map((t, i) => (
              <tr key={i}>
                <td>{seqOf.get(t) ?? i + 1}</td>
                {columns.map((c) => (
                  <td key={c}>
                    {typeof t[c] === "number"
                      ? (t[c] as number).toLocaleString()
                      : String(t[c] ?? "")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
