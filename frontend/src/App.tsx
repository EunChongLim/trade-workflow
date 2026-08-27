import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { createPortal } from "react-dom";
import {
  ReactFlowProvider,
  addEdge,
  applyEdgeChanges,
  applyNodeChanges,
  type Edge,
  type Node,
  type NodeChange,
  type EdgeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import styles from "./App.module.css";
import {
  getActiveRun,
  getAutotradeStatus,
  getCacheCoverage,
  getNodes,
  listRunHistory,
  runPipelineStream,
  type ActiveRunSnapshot,
  type PipelineRunHandle,
  type RunHistoryItem,
} from "./api";
import { deriveAutotradeBadge } from "./autotrade-health";
import {
  collectOrderPlacingNodes,
  orderPlacingRunConfirm,
  runButtonLabel,
} from "./live-order";
import {
  EMPTY_HISTORY,
  advanceHistory,
  canRedo,
  canUndo,
  recordSnapshot,
  redo,
  structureSignature,
  undo,
  type CanvasHistory,
  type CanvasSnapshot,
} from "./canvas-history";
import { cloneSubgraph, type Subgraph } from "./canvas-utils";
import type { CanvasNodeData } from "./CanvasNode";
import { ChatPanel } from "./ChatPanel";
import { CockpitView } from "./CockpitView";
import { LabView } from "./LabView";
import { LibraryPanel } from "./LibraryPanel";
import { ParameterPanel } from "./ParameterPanel";
import { PipelineCanvas, type PipelineCanvasHandle } from "./PipelineCanvas";
import { ResultErrorBoundary } from "./ResultErrorBoundary";
import { SettingsModal } from "./SettingsModal";
import { ShortcutsModal } from "./ShortcutsModal";
import { UserMenu } from "./UserMenu";
import { UsersModal } from "./UsersModal";
import { AutotradeModal, type ActivationSpec } from "./AutotradeModal";
import { isOwner, useAuth } from "./auth-context";
import { useAnyModalOpen } from "./modal-chrome";
import { RunHistoryModal } from "./RunHistoryModal";
import { ResultPanel } from "./ResultPanel";
import { stripHeavyColumns } from "./run-result-cache";
import {
  buildPipelineSpec,
  computeCanvasPositions,
  pipelineSpecToCanvas,
} from "./pipeline-spec";
import {
  loadDraftCanvas,
  loadSelectedWorkspace,
  makeDebouncedDraftPersist,
  persistSelectedWorkspace,
} from "./draft-canvas";
import { NODE_CATEGORIES } from "./node-categories";
import {
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  clampPanelWidth,
  effectivePanelWidth,
  loadPanelLayout,
  persistPanelLayout,
  type PanelLayout,
} from "./panel-layout";
import { getDraft, makeDebouncedDraftPush } from "./draft-mirror";
import { loadSlot, persistSlot } from "./trade-monitor-state";
import { scopedKey } from "./user-scope";
import {
  SUPPORTED_TIMEFRAMES,
  TIMEFRAME_LABELS,
  type AutotradeStatus,
  type DailyNodeCountsEntry,
  type NodeMeta,
  type NodeRunStatus,
  type PipelineResult,
  type TradeRow,
} from "./types";
import { validatePipelineForRun } from "./validate";
import { WorkspaceMenu, type WorkspaceRef } from "./WorkspaceMenu";
import { RunToast } from "./RunToast";
import { WorkspaceToast, type ToastVariant } from "./WorkspaceToast";
import {
  deleteWorkspace,
  getWorkspace,
  listWorkspaces,
  nextAvailableName,
  putWorkspace,
  subscribeWorkspaces,
  type WorkspaceEvent,
} from "./workspaces";

/** 실행 결과 캐시 — 사용자별로 갈린다 (이슈 14 E항). 내 백테스트 산출물이다. */
const RUN_RESULT_STORAGE_BASE = "swing-trader.runResult";

function runResultKey(): string {
  return scopedKey(RUN_RESULT_STORAGE_BASE);
}

/** 복제·붙여넣기 오프셋 — 원본 위에 정확히 겹쳐 안 보이는 일을 막는다. */
const DUPLICATE_OFFSET = { x: 40, y: 40 };

/** 첫 화면은 조종석(오늘의 상황판), 작업장(캔버스)은 옆 탭이다 (PRD S2).
 *  연구실(lab)은 세 번째 탭 — 대화가 주인공, 그래프·결과는 거울 (Task 8). */
type MainTab = "cockpit" | "canvas" | "lab";

function loadStoredRunResult(): PipelineResult | null {
  try {
    const raw = sessionStorage.getItem(runResultKey());
    if (!raw) return null;
    return JSON.parse(raw) as PipelineResult;
  } catch {
    sessionStorage.removeItem(runResultKey());
    return null;
  }
}

function persistRunResult(result: PipelineResult | null): void {
  if (result === null) {
    sessionStorage.removeItem(runResultKey());
    return;
  }
  try {
    sessionStorage.setItem(
      runResultKey(),
      JSON.stringify(stripHeavyColumns(result)),
    );
  } catch (e) {
    // 쿼터 초과가 거의 유일한 원인 — 조용히 버리면 "새로고침하면 결과가 사라진다"가
    // 원인 불명의 버그로 남는다. 최소한 콘솔에는 남긴다.
    console.warn(
      "[run-result] sessionStorage 캐시 저장 실패 — 이번 결과는 새로고침 시 사라집니다.",
      e,
    );
    sessionStorage.removeItem(runResultKey());
  }
}

/** 실행 이력 모달이 렌더 중 죽었을 때의 자리 — 앱은 살아 있고 캔버스도 그대로다.
 *  닫혀 있으면 아무것도 그리지 않는다(에러 상태가 남은 채 모달만 열려 보이는 것 방지). */
function RunHistoryFallback({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <div className={styles.historyFallbackBackdrop} role="presentation" onClick={onClose}>
      <div
        className={styles.historyFallbackCard}
        role="alertdialog"
        aria-label="실행 이력 오류"
        onClick={(e) => e.stopPropagation()}
      >
        <p className={styles.historyFallbackText}>
          실행 이력을 그리는 중 오류가 발생했습니다. 옛 형식의 기록이 섞여 있을 수
          있습니다 — <strong>캔버스와 실행 결과는 그대로입니다.</strong>
        </p>
        <button type="button" className={styles.historyFallbackButton} onClick={onClose}>
          닫기
        </button>
      </div>
    </div>
  );
}

/** 백엔드 응답에 프론트가 모르는 카테고리가 있으면 개발 중에 알린다.
 *  손으로 옮긴 상수 사본(node-categories.test.ts)과 달리 **실제 응답**을 보므로
 *  진짜 드리프트를 잡는다. 렌더는 catch-all이 이미 처리하므로 경고만. */
function warnOnUnknownCategories(meta: NodeMeta[]): void {
  if (!import.meta.env.DEV) return;
  const known = new Set<string>(NODE_CATEGORIES);
  const unknown = [...new Set(meta.map((m) => m.category))].filter(
    (c) => !known.has(c),
  );
  if (unknown.length === 0) return;
  console.warn(
    `[node-categories] 백엔드에 프론트가 모르는 카테고리가 있습니다: ${unknown.join(
      ", ",
    )} — frontend/src/node-categories.ts에 라벨·색·순서를 추가하세요.`,
  );
}

/** 텍스트 입력 중이면 전역 단축키를 양보한다. */
function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || typeof el.tagName !== "string") return false;
  const tag = el.tagName.toLowerCase();
  return (
    tag === "input" ||
    tag === "textarea" ||
    tag === "select" ||
    el.isContentEditable === true
  );
}

export default function App() {
  // 거래 평면(자동매매·Trade 실테스트) 노출의 **단일 판정점** (이슈 15 E항).
  // 최종 방어선은 백엔드다 — 여기서 하는 일은 못 쓸 것을 내밀지 않는 것뿐.
  const { user } = useAuth();
  const owner = isOwner(user);
  // 첫 화면 = **오늘의 상황판** (PRD S2, 사용자 결정 2026-08-19). 캔버스는
  // 별도 탭이다. 멤버에게는 상황판이 없으므로(거래 평면 · 백엔드 403) 탭 자체가
  // 없고 캔버스가 곧 첫 화면 — 자동매매·사용자관리 버튼과 같은 규칙이다.
  // **저장하지 않는다**: "앱을 열면 상황판"이 결정이므로 매번 여기서 시작한다.
  const [tab, setTab] = useState<MainTab>(() => (owner ? "cockpit" : "canvas"));
  const canvasTab = tab === "canvas";
  // 스트림 콜백(마운트 시점 클로저)이 "지금" 탭을 읽는 통로 — 실행 완료/실패
  // 토스트(이슈 06)는 그 시점의 탭이 캔버스인지로 노이즈 여부를 가른다.
  const tabRef = useRef(tab);
  useEffect(() => {
    tabRef.current = tab;
  });
  // 캔버스는 한 번 보여 준 뒤로는 **숨기기만** 한다 — 언마운트하면 뷰포트
  // (확대·이동)와 React Flow 내부 상태가 탭을 옮길 때마다 초기화된다. 반대로
  // 처음부터 숨긴 채 마운트하면 크기 0에서 fitView가 돌아 엉뚱한 뷰포트가
  // 남으므로, **처음 캔버스 탭에 들어갈 때** 마운트한다.
  const [canvasMounted, setCanvasMounted] = useState(canvasTab);
  // ChatPanel은 **정확히 한 번**만 마운트된다 — 캔버스↔연구실을 오가며 다시
  // 만들면 소켓이 끊겨 진행 중인 턴이 죽는다(리뷰 Critical, /ws/chat은
  // per-connection이지 브로드캐스트가 아니다). 캔버스·연구실 둘 중 하나를
  // **처음** 들어가는 순간 두 자리(도킹·연구실)를 모두 마련해 두고, 그 뒤로는
  // createPortal로 대상만 옮긴다 — 아직 안 가본 탭으로 처음 넘어가는 순간에도
  // 자리가 이미 있어야 하므로(늦게 만들면 그 한 틱 동안 자리가 없어 마운트이
  // 끊긴다), 두 자리를 항상 같이 만든다.
  //
  // **container를 바꾸는 createPortal은 그 자체로 재마운트를 일으킨다** —
  // React는 Portal 파이버를 `containerInfo`로 비교해서 바뀌면 다른 포탈로
  // 보고 언마운트+재마운트한다(실측: 최초 시도에서 마운트 횟수가 늘었다,
  // App.lab-tab.test.tsx의 마운트-횟수 테스트가 이걸 잡아냈다). 그래서
  // container는 **절대 안 바뀌는 detached 노드 하나**로 고정하고, 그 노드를
  // tab이 바뀔 때마다 알맞은 자리로 **순수 DOM 이동**(appendChild)만 시킨다 —
  // React 조정 밖의 일이라 언마운트로 보이지 않는다.
  const [chatInfraMounted, setChatInfraMounted] = useState(canvasTab);
  // 연구실의 그래프 거울(PipelineCanvas)은 캔버스 탭과 같은 이유로 **처음
  // 연구실 탭에 들어갈 때만** 마운트한다 — 숨은 채(폭 0) 마운트하면 ReactFlow의
  // fitView가 엉뚱한 뷰포트로 굳는다(PipelineCanvas.tsx의 fitView 주석과 동일
  // 문제). 채팅 자리(위)와 달리 이건 탭을 실제로 봐야만 안전하다.
  const [labGraphMounted, setLabGraphMounted] = useState(false);
  const [chatHost] = useState(() => {
    const el = document.createElement("div");
    el.style.display = "flex";
    el.style.flexDirection = "column";
    el.style.height = "100%";
    el.style.minHeight = "0";
    return el;
  });
  const dockChatPlaceholderRef = useRef<HTMLDivElement | null>(null);
  const labChatPlaceholderRef = useRef<HTMLDivElement | null>(null);
  const [library, setLibrary] = useState<NodeMeta[]>([]);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  // 드래프트 복원은 노드·엣지를 **같은 읽기에서 한 번에** 시드한다.
  // (예전에는 엣지만 []로 두고 setTimeout(0) effect에서 뒤늦게 복원했는데,
  //  "RF가 콜드 마운트 시 초기 엣지를 버린다"는 전제가 12.10.2에는 없었다.
  //  엣지가 안 그려지는 실제 조건은 '노드가 아직 측정되지 않음'이고, 측정은
  //  ResizeObserver가 한다 — 엣지를 늦게 넣는 것과 무관.
  //  진단: .scratch/product-benchmark/issues/11)
  const [initialDraft] = useState(loadDraftCanvas);
  const [nodes, setNodes] = useState<Node[]>(() => initialDraft?.nodes ?? []);
  const [edges, setEdges] = useState<Edge[]>(() => initialDraft?.edges ?? []);
  // 실행 봉 단위 (ADR 0013/0014). 엔진 지원(D·15m)만 셀렉터에 노출 —
  // 미지원 값은 저장이 거부되므로 고를 수 없어야 정직하다. 로드한 스펙의
  // 값을 따라가고, 새/삭제 캔버스는 "D"로 리셋. 드래프트 복원 포함.
  const [timeframe, setTimeframe] = useState<string>(
    () => initialDraft?.timeframe ?? "D",
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [running, setRunning] = useState(false);
  // [실행] 클릭 ~ 스트림 시작 사이(커버리지 점검 await 창) — 이 창에서도
  // "실행 준비 중"을 보여준다(이슈 05: 클릭 즉시 이전 에러를 지우고 나면
  // 아무 표시 없는 공백이 남으면 안 된다).
  const [preparing, setPreparing] = useState(false);
  const [runResult, setRunResult] = useState<PipelineResult | null>(() =>
    loadStoredRunResult(),
  );
  const [runError, setRunError] = useState<string | null>(null);
  const [nodeStatus, setNodeStatus] = useState<Record<string, NodeRunStatus>>({});
  // 마지막 실행에서 노드별 통과 행(종목) 수 — 캔버스 done 배지 옆 'N건' (funnel 가시화)
  const [nodeRows, setNodeRows] = useState<Record<string, number>>({});
  // 편집 중 상시 구조 검증 (400ms 디바운스, 1ms 순수 함수 — '무거운 작업 자동
  // 트리거 거부'와 무관). 실행 시점 게이트와 분리된 조용한 경고 채널 —
  // 카메라 이동·선택 없음 (.scratch/streamsets-ux/issues/04).
  const [editWarnings, setEditWarnings] = useState<Record<string, string>>({});
  useEffect(() => {
    if (library.length === 0) return; // 라이브러리 로드 전 오탐 방지
    const t = setTimeout(() => {
      const issues = validatePipelineForRun(nodes, edges, library, { isOwner: owner });
      const map: Record<string, string> = {};
      for (const i of issues) if (!(i.nodeId in map)) map[i.nodeId] = i.reason;
      setEditWarnings(map);
    }, 400);
    return () => clearTimeout(t);
  }, [nodes, edges, library, owner]);
  // 노드 내부 종목 단위 진행 (있으면 진행률 바를 종목 기준으로 교체)
  const [nodeProgress, setNodeProgress] = useState<{
    node_id: string;
    done: number;
    total: number;
    label?: string | null;
    unit?: string;
  } | null>(null);
  // Trade 라이브 모니터링 — 노드별 누적 거래 행. 실행 시작 시 현재 캔버스 슬롯 전체 초기화 (스펙 §3).
  // IndexedDB 비동기 load (이슈 04) — 첫 렌더에는 빈 state, load 완료 후 update.
  const [partialTrades, setPartialTrades] = useState<Record<string, TradeRow[]>>(
    {},
  );
  // Trade Monitor "노드 카운트" 탭 — Trade 메타 노드별로 영업일 카운트 entry 누적.
  const [dailyNodeCounts, setDailyNodeCounts] = useState<
    Record<string, DailyNodeCountsEntry[]>
  >({});
  // 이 캔버스의 마지막 실행 완료 시각 (ISO) — 모니터 슬롯과 함께 영속.
  const [lastRunAt, setLastRunAt] = useState<string | null>(null);
  const [tradeMonitorOpen, setTradeMonitorOpen] = useState(false);
  // 사용자 입력 변경(setPartialTrades 등)이 일어났는지 추적 — load 완료 전
  // 사용자가 새 실행을 시작해서 빈 state를 덮어 쓸 위험 → load skip 신호.
  const _userInitiatedChangeRef = useRef(false);

  // beforeunload 가드 — 실행 중 의도치 않은 새로고침/탭 닫기 방지.
  // 백엔드 cancel-on-disconnect는 의도된 자가치유라 그대로(이슈 04).
  // running일 때만 listener 활성, 종료(done/cancelled/fatal/error) 시 해제.
  useEffect(() => {
    if (!running) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [running]);

  // ISO YYYY-MM-DD. 빈 문자열이면 백엔드가 date.today() 사용 (Live 모드).
  const [referenceTime, setReferenceTime] = useState<string>("");
  const runHandleRef = useRef<PipelineRunHandle | null>(null);
  // onRun의 coverage 점검 await 동안 재클릭 차단 — runHandleRef는
  // runPipelineStream 후에야 set되므로 그것만으로는 재진입을 못 막는다.
  const _coverageCheckingRef = useRef(false);
  const canvasRef = useRef<PipelineCanvasHandle | null>(null);
  // ── Claude–Canvas 워크스페이스 동기화 (ADR 0007) ──
  // 일찍 선언 — persistDraft useEffect가 currentWorkspace를 참조하므로.
  //
  // 새로고침을 넘어 선택이 살아남는다 (감사 F-7). 드래프트 캔버스(내용)와
  // **같은 읽기 시점**에 라벨을 되살려, 저장해 둔 캔버스가 미저장 초안처럼
  // 보이던 것을 없앤다. 복원 대상은 user/* 뿐 — 근거는 draft-canvas.ts 주석.
  const [currentWorkspace, setCurrentWorkspace] = useState<WorkspaceRef | null>(
    loadSelectedWorkspace,
  );
  // AI가 현재 캔버스를 수정했을 때 표시하는 배지 — 일찍 선언
  // (draft 미러 push 게이팅 useEffect가 참조).
  const [aiModifiedBadge, setAiModifiedBadge] = useState(false);
  // 캔버스 키 — 런 기록·AI 대화·모니터 슬롯의 공통 식별자 (스펙 §0)
  const wsKey = currentWorkspace
    ? `${currentWorkspace.namespace}/${currentWorkspace.name}`
    : "draft";
  // onRun async 게이트(coverage await) 중 캔버스 전환 감지용 최신 키 미러
  const wsKeyRef = useRef(wsKey);
  useEffect(() => {
    wsKeyRef.current = wsKey;
  });
  const [workspaceRefreshKey, setWorkspaceRefreshKey] = useState(0);

  // ── 연구실(lab) — 실험 목록은 RunHistoryModal과 같은 소스(GET /run-history,
  // R1) 하나뿐이다. 새 엔드포인트를 만들지 않는다 — list_runs는 AI의 도구이지
  // 화면 전용 API가 아니라, 두 번째 경로를 두면 사용자와 AI가 다른 목록을 본다.
  const [labRuns, setLabRuns] = useState<RunHistoryItem[]>([]);
  const [labRunsStatus, setLabRunsStatus] = useState<"ok" | "error" | "unknown">(
    "unknown",
  );
  const [labRunsError, setLabRunsError] = useState<string | undefined>(undefined);
  const [selectedLabRun, setSelectedLabRun] = useState<RunHistoryItem | null>(null);
  // "이번 대화 실행 횟수" — 제한이 아니라 관측(연구실 설계 §1). 캔버스(스레드)가
  // 바뀌면 다른 대화이므로 0부터 다시 센다.
  const [labRunCountThisSession, setLabRunCountThisSession] = useState(0);

  // effect 본문에서 setState를 동기 호출하지 않는다(set-state-in-effect 회피,
  // SettingsModal·AutotradeModal과 같은 관례) — 목록 상태는 오직 fetch의
  // .then/.catch 안에서만 바뀐다. 재조회가 **진행 중인 동안**에는 이전 상태를
  // 그대로 둔다(매번 "아직 불러오지 않았습니다"로 되돌리며 깜빡이지 않는다) —
  // 다만 조회가 **실패로 끝나면** rows는 비운다. LabView는 runsStatus==="error"
  // 일 때 목록을 아예 렌더하지 않으므로(LoadFailure만 말한다) 옛 rows를 들고
  // 있어 봐야 아무 데도 안 쓰이는 죽은 상태이고, 남겨 두면 "실패 배너 옆에
  // 옛 결과가 보인다"는 오해를 부른다 — 실패와 없음을 섞지 않는다(리뷰 Minor 2).
  const refreshLabRuns = useCallback(() => {
    return listRunHistory(wsKey)
      .then((rows) => {
        setLabRuns(rows);
        setLabRunsStatus("ok");
        setLabRunsError(undefined);
        return rows;
      })
      .catch((e: Error) => {
        setLabRuns([]);
        setLabRunsStatus("error");
        setLabRunsError(e.message);
        return [] as RunHistoryItem[];
      });
  }, [wsKey]);

  // 연구실 탭에 들어갈 때(+ 캔버스 전환) 목록을 새로 읽는다 — RunHistoryModal의
  // "열 때마다 다시 조회" 관례와 같다.
  useEffect(() => {
    if (tab !== "lab") return;
    void refreshLabRuns();
  }, [tab, refreshLabRuns]);

  // 캔버스가 바뀌면 다른 연구실이다 — 이전 캔버스의 선택·횟수·목록 상태가
  // 새 캔버스에 남아 있으면 "지금 이 캔버스 얘기"처럼 잘못 읽힌다. useEffect가
  // 아니라 **렌더 중 조정**(React 공식 패턴 — "Adjusting state when a prop
  // changes", useState로 이전 값을 들고 비교. ref는 렌더 중 읽기·쓰기가 금지라
  // 안 된다 — react-hooks/refs) — set-state-in-effect 규칙과도 충돌하지 않는다.
  const [labRunsWsKeySeen, setLabRunsWsKeySeen] = useState(wsKey);
  if (labRunsWsKeySeen !== wsKey) {
    setLabRunsWsKeySeen(wsKey);
    setSelectedLabRun(null);
    setLabRunCountThisSession(0);
    setLabRunsStatus("unknown");
    setLabRunsError(undefined);
    setLabRuns([]);
  }

  const handleSelectLabRun = useCallback(
    (runId: string) => {
      setSelectedLabRun(labRuns.find((r) => r.run_id === runId) ?? null);
    },
    [labRuns],
  );

  // ChatPanel → "이 스레드에서 방금 백테스트를 **시작**했다"(Task C1 — 끝을
  // 기다리지 않는다) — "이번 대화 실행 횟수"만 여기서 센다. 거울이 실제
  // 결과를 따라가는 일(선택·목록 새로고침)은 더 이상 시작 시점엔 못 한다
  // (run_id가 아직 없다) — LabView의 ActiveRunPanel 폴링이 완료 시점에
  // handleActiveRunCompleted로 넘긴다. mine 게이트는 ChatPanel이 맡는다.
  // ── 실행 완료/실패 토스트 (이슈 06) ────────────────────────────────────────
  // 완료를 보여줄 화면(연구실 ActiveRunPanel·캔버스 결과 패널)이 지금 안 보일
  // 때만 띄운다. action = [결과 열기]가 데려갈 탭.
  const [runToast, setRunToast] = useState<{
    kind: "done" | "error";
    message: string;
    action: MainTab;
  } | null>(null);
  // AI 배경 런 감시 — backtest_started 후 종료를 목격할 때까지만 true.
  // 연구실 탭에서는 LabView의 폴링이 그 역할이라 App 폴링은 쉰다(이중 폴링
  // 금지 — showActiveRun 설계 제약과 같은 이유).
  const [bgRunWatch, setBgRunWatch] = useState(false);

  const handleBacktestStarted = useCallback(() => {
    setLabRunCountThisSession((c) => c + 1);
    // 연구실 밖 탭에서도 완료를 알리기 위한 감시 시작(이슈 06) — 아래
    // bgRunWatch effect가 종료를 볼 때까지 폴링한다.
    setBgRunWatch(true);
  }, []);

  // LabView(ActiveRunPanel 폴링) → running에서 종료로 막 넘어갔다 — 실험
  // 목록을 새로 읽는다(R1, RunHistoryModal과 같은 소스). done이면 방금 끝난
  // 그 런을 거울이 가리키도록 고른다(예전 handleBacktestRan이 하던 일과
  // 같은 UX, 다만 완료 시점으로 옮겨졌다 — 시작 시점엔 run_id가 없었다).
  const handleActiveRunCompleted = useCallback(
    (snapshot: ActiveRunSnapshot) => {
      // 연구실이 직접 완료를 목격했다 — App 쪽 배경 감시는 더 볼 것이 없다.
      setBgRunWatch(false);
      if (snapshot.status === "done" && snapshot.result) {
        const runId = snapshot.result.run_id;
        void refreshLabRuns().then((rows) => {
          const found = rows.find((r) => r.run_id === runId);
          if (found) setSelectedLabRun(found);
        });
      } else {
        void refreshLabRuns();
      }
    },
    [refreshLabRuns],
  );

  // AI 배경 런의 연구실 밖 완료 감시(이슈 06) — LabView 폴링과 동일한 규약
  // (2초 간격·종료 시 중단·폴링 실패는 재시도하지 않음)으로, 연구실이 안 보일
  // 때만 App이 대신 지켜본다. 종료를 목격하면 토스트를 띄우고 실험 목록을
  // 새로고침한다(연구실로 돌아왔을 때 결과가 이미 준비돼 있도록).
  useEffect(() => {
    if (!bgRunWatch || tab === "lab") return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const poll = (): void => {
      getActiveRun()
        .then((snap) => {
          if (cancelled) return;
          if (snap.status === "running") {
            timer = setTimeout(poll, 2000);
            return;
          }
          setBgRunWatch(false);
          const ws = snap.workspace ?? "";
          if (snap.status === "done") {
            setRunToast({
              kind: "done",
              message: `${ws} 백테스트 완료 — 결과가 준비됐습니다`,
              action: "lab",
            });
            handleActiveRunCompleted(snap);
          } else if (snap.status === "error") {
            setRunToast({
              kind: "error",
              message: `${ws} 백테스트 실패 — ${snap.error ?? "원인 미상"}`,
              action: "lab",
            });
            handleActiveRunCompleted(snap);
          }
          // cancelled/null — 사용자가 이미 아는 종료(취소는 본인이 눌렀다) —
          // 감시만 조용히 끝낸다.
        })
        .catch(() => {
          // 폴링 실패는 재시도하지 않는다(가치 약한 자동 재시도 거부, 저장소
          // 관례) — 탭 전환이 이 effect를 다시 돌리는 다음 기회다.
        });
    };
    poll();
    return () => {
      cancelled = true;
      if (timer !== null) clearTimeout(timer);
    };
  }, [bgRunWatch, tab, handleActiveRunCompleted]);

  // 연구실의 그래프는 캔버스와 같은 스펙을 보여주는 **읽기전용 거울**이지만
  // 배열까지 공유하지는 않는다 — 폭이 다른 두 ReactFlow 인스턴스가 같은
  // 배열에 각자 측정값을 되써 넣으면 서로의 치수를 덮어써 흔들린다. 그래서
  // 원본이 바뀔 때만 한 방향으로 복사하고, 거울 안에서의 변화(선택 등)는
  // 거울 안에만 머문다.
  // 렌더 중 조정(useState로 이전 참조와 비교 — ref는 렌더 중 못 읽는다,
  // react-hooks/refs) — set-state-in-effect 규칙 회피, 위 wsKey 리셋과 같은 이유.
  const [labMirrorNodes, setLabMirrorNodes] = useState<Node[]>(nodes);
  const [labMirrorEdges, setLabMirrorEdges] = useState<Edge[]>(edges);
  const [labMirrorNodesSource, setLabMirrorNodesSource] = useState(nodes);
  if (labMirrorNodesSource !== nodes) {
    setLabMirrorNodesSource(nodes);
    setLabMirrorNodes(nodes);
  }
  const [labMirrorEdgesSource, setLabMirrorEdgesSource] = useState(edges);
  if (labMirrorEdgesSource !== edges) {
    setLabMirrorEdgesSource(edges);
    setLabMirrorEdges(edges);
  }
  const onLabMirrorNodesChange = useCallback(
    (changes: NodeChange<Node>[]) =>
      setLabMirrorNodes((nds) => applyNodeChanges(changes, nds)),
    [],
  );
  const onLabMirrorEdgesChange = useCallback(
    (changes: EdgeChange<Edge>[]) =>
      setLabMirrorEdges((eds) => applyEdgeChanges(changes, eds)),
    [],
  );
  const labMirrorNoop = useCallback(() => {}, []);

  // 슬롯 소유권 — loadSlot 적용(또는 사용자 실행 시작) 후에만 persist 허용.
  // StrictMode 마운트 cleanup(빈 초기 state)·전환 직후 load 미완 창에서의
  // 잘못된 키 기록(슬롯 소실·교차 오염)을 차단한다.
  const ownedKeyRef = useRef<string | null>(null);

  // 캔버스 전환 시 그 캔버스의 모니터 슬롯 로드 (이전 슬롯은 아래 wsKey-cleanup
  // flush가 전환 직전 즉시 1회 저장 — 디바운스 대기분 유실 방지)
  useEffect(() => {
    let cancelled = false;
    _userInitiatedChangeRef.current = false;
    loadSlot(wsKey).then((slot) => {
      // skip 시 소유 선언도 skip — cancelled면 이미 다른 키로 전환된 것이고,
      // 사용자 실행 시작이면 onRun이 해당 시점 키의 소유를 이미 선언했다.
      if (cancelled || _userInitiatedChangeRef.current) return;
      setPartialTrades(slot.partialTrades);
      setDailyNodeCounts(slot.dailyNodeCounts);
      setLastRunAt(slot.lastRunAt);
      ownedKeyRef.current = wsKey; // 이 effect의 키(클로저) — 적용 완료 = 소유
    });
    return () => {
      cancelled = true;
    };
  }, [wsKey]);

  // 전환 직전 이전 슬롯 즉시 flush (디바운스 대기분 유실 방지).
  // slotRef는 매 커밋 최신 상태로 갱신 — wsKey 변경 cleanup 시점에는 아직
  // 이전 키의 마지막 상태(loadSlot은 비동기, cleanup은 동기라 순서 안전).
  const slotRef = useRef({ partialTrades, dailyNodeCounts, lastRunAt });
  useEffect(() => {
    slotRef.current = { partialTrades, dailyNodeCounts, lastRunAt };
  });
  useEffect(() => {
    return () => {
      // 소유 가드 — owned !== wsKey(이 effect 클로저의 이전 키)면 이 키의 슬롯이
      // state에 적재된 적 없다는 뜻 (StrictMode 첫 cleanup의 빈 초기 state,
      // 또는 load 미완 상태의 빠른 재전환). 그대로 쓰면 소실·교차 오염.
      if (ownedKeyRef.current !== wsKey) return;
      persistSlot(wsKey, slotRef.current); // 이전 키의 마지막 상태
    };
  }, [wsKey]);

  // 디바운스 persist — partialTrades가 빈번하게 변경, 1초/회 이하로 write.
  // useRef로 타이머 유지(렌더 재생성 안 함).
  const _persistTimerRef = useRef<number | null>(null);
  useEffect(() => {
    if (_persistTimerRef.current !== null) {
      window.clearTimeout(_persistTimerRef.current);
    }
    _persistTimerRef.current = window.setTimeout(() => {
      // 소유 가드 (위 flush와 동일) — 전환 직후 load 적용 전 창에서
      // 이전 캔버스 데이터가 새 키로 기록되는 것을 차단.
      if (ownedKeyRef.current !== wsKey) return;
      persistSlot(wsKey, { partialTrades, dailyNodeCounts, lastRunAt });
    }, 600);
    return () => {
      if (_persistTimerRef.current !== null) {
        window.clearTimeout(_persistTimerRef.current);
      }
    };
  }, [partialTrades, dailyNodeCounts, lastRunAt, wsKey]);

  useEffect(() => {
    getNodes()
      .then((meta) => {
        setLibrary(meta);
        warnOnUnknownCategories(meta);
      })
      .catch((e: Error) => setLibraryError(e.message));
  }, []);

  useEffect(() => {
    persistRunResult(runResult);
  }, [runResult]);

  // 드래프트 캔버스(노드+엣지+파라미터)를 변경 시 디바운스 자동저장.
  // localStorage 단독 — S5 활성 스펙 서버 영속과는 별개 (다른 생애주기).
  // claude/* 워크스페이스 보기 중에는 *드래프트가 덮어씌워지지 않도록* skip.
  const persistDraft = useMemo(() => makeDebouncedDraftPersist(400), []);
  useEffect(() => {
    if (currentWorkspace?.namespace === "claude") return;
    persistDraft({ nodes, edges, timeframe });
  }, [nodes, edges, timeframe, persistDraft, currentWorkspace]);

  // 내용 옆에 라벨도 함께 영속 (감사 F-7) — 디바운스 없음(선택은 드물고 싸다).
  useEffect(() => {
    persistSelectedWorkspace(currentWorkspace);
  }, [currentWorkspace]);

  // draft 서버 미러 push — AI 패널이 현재 draft 구성을 읽는 통로 (이슈 02).
  // draft 캔버스일 때만: 다른 워크스페이스 내용이 draft 미러를 오염시키지 않게.
  // AI 수정 배지 표시 중엔 정지+대기분 폐기 — 캔버스의 pre-AI 상태가 미러의
  // AI 수정본을 되덮는 last-write-wins 파괴 방지 (멀티에이전트 리뷰 확정 major).
  // 배지 해제(새로고침=AI본 적용) 후 재개되므로 미러는 다시 캔버스를 추종한다.
  const pushDraftMirror = useMemo(() => makeDebouncedDraftPush(400), []);
  useEffect(() => {
    if (currentWorkspace !== null) return;
    if (aiModifiedBadge) {
      pushDraftMirror.cancel();
      return;
    }
    pushDraftMirror(buildPipelineSpec(nodes, edges, timeframe));
  }, [nodes, edges, timeframe, pushDraftMirror, currentWorkspace, aiModifiedBadge]);

  const onNodesChange = useCallback(
    (changes: NodeChange<Node>[]) =>
      setNodes((nds) => applyNodeChanges(changes, nds)),
    [],
  );

  const onEdgesChange = useCallback(
    (changes: EdgeChange<Edge>[]) =>
      setEdges((eds) => applyEdgeChanges(changes, eds)),
    [],
  );

  const onAddNode = useCallback(
    (node: Node<CanvasNodeData>) => setNodes((nds) => nds.concat(node)),
    [],
  );

  const onConnect = useCallback(
    (edge: Edge) => setEdges((eds) => addEdge(edge, eds)),
    [],
  );

  const onParamChange = useCallback(
    (nodeId: string, key: string, value: unknown) => {
      setNodes((nds) =>
        nds.map((n) => {
          if (n.id !== nodeId) return n;
          const data = n.data as CanvasNodeData;
          const nextParams = { ...data.params, [key]: value };
          return { ...n, data: { ...data, params: nextParams } };
        }),
      );
    },
    [],
  );

  // 우회(bypass) 토글 — 노드를 지우지 않고 층만 뺀다. 파라미터는 그대로 두어
  // "정확히 한 비트만 다른 두 스펙"이 되도록 한다 (이슈 07).
  const onToggleBypass = useCallback((nodeId: string, disabled: boolean) => {
    setNodes((nds) =>
      nds.map((n) => {
        if (n.id !== nodeId) return n;
        const data = n.data as CanvasNodeData;
        if (data.disabled === disabled) return n;
        return { ...n, data: { ...data, disabled } };
      }),
    );
  }, []);

  const onDeleteNode = useCallback((nodeId: string) => {
    setNodes((nds) => nds.filter((n) => n.id !== nodeId));
    setEdges((eds) =>
      eds.filter((e) => e.source !== nodeId && e.target !== nodeId),
    );
    setSelectedId((cur) => (cur === nodeId ? null : cur));
    setNodeStatus((cur) => {
      const next = { ...cur };
      delete next[nodeId];
      return next;
    });
    setNodeRows((cur) => {
      const next = { ...cur };
      delete next[nodeId];
      return next;
    });
  }, []);

  const selectedData = useMemo<CanvasNodeData | null>(() => {
    if (!selectedId) return null;
    const node = nodes.find((n) => n.id === selectedId);
    return node ? (node.data as CanvasNodeData) : null;
  }, [nodes, selectedId]);

  const focusAndSelect = useCallback((nodeId: string) => {
    setSelectedId(nodeId);
    canvasRef.current?.focusNode(nodeId);
  }, []);

  // 이번 캔버스에서 **실제 주문을 내는** Trade 노드들 (감사 마찰 #3).
  // 헤더 실행 버튼의 색·문구와 실행 직전 확인 대화상자가 이 하나를 공유한다
  // — 캔버스 노드·파라미터 패널도 같은 판정 함수(live-order.ts)를 쓴다.
  const orderPlacingNodes = useMemo(
    () => collectOrderPlacingNodes(nodes),
    [nodes],
  );
  const orderPlacingRun = orderPlacingNodes.length > 0;

  // 수동 '정렬' — 로드 시 grid 배치를 현재 캔버스에 재적용 (자동 아님, 명시 버튼).
  //
  // confirm을 뗐다 (UI/UX 감사 마찰 #4). 위험 위계가 뒤집혀 있었다: **화면
  // 배치만 바뀌는** 정렬에는 확인 대화상자가 있고, 증권사에 주문을 내보내는
  // 실행에는 없었다. 정렬은 좌표 변경이라 `structureSignature`가 잡고
  // Ctrl+Z로 그대로 되돌아간다 — 이미 있는 undo가 확인 대화상자보다 낫다.
  // 마찰은 되돌릴 수 없는 것에만 붙인다.
  const onAutoArrange = useCallback(() => {
    if (nodes.length === 0) return;
    const positions = computeCanvasPositions(nodes, edges);
    setNodes((nds) =>
      nds.map((n) => {
        const p = positions.get(n.id);
        return p ? { ...n, position: p } : n;
      }),
    );
    canvasRef.current?.fitView();
  }, [nodes, edges]);

  const onRun = useCallback(async () => {
    // 이미 실행 중 / coverage 점검 await 중 재클릭
    if (runHandleRef.current !== null || _coverageCheckingRef.current) return;

    // 이전 실행의 에러는 클릭 **즉시** 지운다(이슈 05) — 아래 커버리지 점검
    // await 뒤로 미루면 그 창 동안 옛 에러가 "아직 실패 중"처럼 남는다.
    // 검증 실패는 바로 다음 블록이 새 에러로 다시 채운다.
    setRunError(null);

    // 실행 전 검증 — 입력 연결/필수 파라미터
    const issues = validatePipelineForRun(nodes, edges, library, { isOwner: owner });
    if (issues.length > 0) {
      const invalidStatus: Record<string, NodeRunStatus> = {};
      for (const n of nodes) invalidStatus[n.id] = "pending";
      for (const issue of issues) invalidStatus[issue.nodeId] = "error";
      setNodeStatus(invalidStatus);
      setRunError(
        issues
          .map((i) => `[${i.nodeId}] ${i.reason}`)
          .join("\n"),
      );
      focusAndSelect(issues[0].nodeId);
      return;
    }

    const spec = buildPipelineSpec(nodes, edges, timeframe);
    if (referenceTime) spec.reference_time = referenceTime;

    // 실주문 실행 확인 (감사 마찰 #3) — **네트워크 왕복 앞**에 둔다.
    // 어느 계좌에 몇 종목까지 주문이 나가는지 적고, 취소하면 실행 상태는
    // 바뀌지 않는다(위에서 지운 이전 에러만 예외 — 이슈 05).
    // `백테스트`는 이 분기를 타지 않는다 — 분석 평면의 실행 속도는 그대로다.
    const confirmText = orderPlacingRunConfirm(orderPlacingNodes);
    if (confirmText !== null && !window.confirm(confirmText)) return;

    // 여기부터 스트림 시작(setRunning) 전까지가 "준비 중" 창 — 아래 모든
    // 이탈 경로(confirm 취소·키 변경·정상 시작)가 각자 표시를 내린다.
    setPreparing(true);

    // 미캐시 사전 점검 (스펙 §5) — 점검 실패는 무시하고 진행(보조 기능).
    // confirm 취소 시 실행 상태 변경 없이 return (setRunning 앞에서 return).
    _coverageCheckingRef.current = true;
    try {
      const cov = await getCacheCoverage(spec);
      if (cov.checkable && cov.missing > 0) {
        const ok = window.confirm(
          `미캐시 ${cov.missing}/${cov.total}종목 — KIS 실호출로 수 분 이상 걸릴 수 있습니다.\n\n진행할까요?`,
        );
        if (!ok) {
          setPreparing(false);
          return;
        }
      }
    } catch {
      // 점검 API 실패 — 경고 없이 진행
    } finally {
      _coverageCheckingRef.current = false;
    }

    // 점검 await 중 캔버스가 바뀌었으면 이 실행을 중단 — 옛 키 클로저로 진행 금지
    if (wsKeyRef.current !== wsKey) {
      setPreparing(false);
      return;
    }

    setPreparing(false);
    setRunning(true);

    // 이 캔버스 슬롯 초기화 — 이전 실행 잔존이 새 실행처럼 보이는 혼동 제거 (스펙 §3).
    // ref는 진행 중인 loadSlot이 늦게 완료돼 빈 슬롯을 덮어쓰는 race 방지 신호.
    _userInitiatedChangeRef.current = true;
    ownedKeyRef.current = wsKey; // 사용자 실행 시작 = load 미완이어도 이 키 슬롯 소유
    setPartialTrades({});
    setDailyNodeCounts({});

    const initialStatus: Record<string, NodeRunStatus> = {};
    for (const n of nodes) initialStatus[n.id] = "pending";
    setNodeStatus(initialStatus);
    setNodeRows({});
    // 이번 실행용 빈 결과 — finished 이벤트가 노드별로 채워 실행 중에도
    // 완료 노드를 클릭해 미리볼 수 있다. done에서 최종 결과로 교체.
    setRunResult({ node_results: {}, terminal_node_ids: [] });
    setNodeProgress(null);

    const handle = runPipelineStream(spec, wsKey, (event) => {
      switch (event.type) {
        case "started":
          setNodeStatus((cur) => ({ ...cur, [event.node_id]: "running" }));
          break;
        case "node_progress":
          setNodeProgress({
            node_id: event.node_id,
            done: event.done,
            total: event.total,
            label: event.label,
            unit: event.unit,
          });
          if (event.partial_trades && event.partial_trades.length > 0) {
            setPartialTrades((cur) => ({
              ...cur,
              [event.node_id]: [
                ...(cur[event.node_id] ?? []),
                ...(event.partial_trades ?? []),
              ],
            }));
          }
          if (event.daily_node_counts && event.daily_node_counts.length > 0) {
            setDailyNodeCounts((cur) => ({
              ...cur,
              [event.node_id]: [
                ...(cur[event.node_id] ?? []),
                ...(event.daily_node_counts ?? []),
              ],
            }));
          }
          break;
        case "finished":
          setNodeStatus((cur) => ({ ...cur, [event.node_id]: "done" }));
          // 카운트만 저장 (rows 참조 금지 — 대형 실행에서 상태 비대화 방지)
          setNodeRows((cur) => ({ ...cur, [event.node_id]: event.rows.length }));
          // 그 노드의 종목 진행이 끝났으면 종목 바 해제 → 노드 바로 복귀
          setNodeProgress((cur) =>
            cur && cur.node_id === event.node_id ? null : cur,
          );
          // 완료 노드 결과를 부분 누적 — 실행 중 그 노드 클릭 시 미리보기
          setRunResult((prev) => {
            const base = prev ?? { node_results: {}, terminal_node_ids: [] };
            return {
              node_results: {
                ...base.node_results,
                [event.node_id]: event.rows,
              },
              terminal_node_ids: base.terminal_node_ids,
            };
          });
          break;
        case "skipped":
          setNodeStatus((cur) => ({ ...cur, [event.node_id]: "skipped" }));
          break;
        case "error":
          setNodeStatus((cur) => ({ ...cur, [event.node_id]: "error" }));
          setRunError(event.message);
          focusAndSelect(event.node_id);
          break;
        case "cancelled":
          setNodeStatus((cur) => {
            const next = { ...cur };
            for (const [k, v] of Object.entries(next)) {
              if (v === "running") next[k] = "cancelled";
            }
            return next;
          });
          setRunning(false);
          setNodeProgress(null);
          runHandleRef.current = null;
          break;
        case "done":
          setRunResult(event.result);
          setRunning(false);
          setNodeProgress(null);
          setLastRunAt(new Date().toISOString());
          runHandleRef.current = null;
          // 캔버스 밖 탭에서 끝났다 — 결과 패널이 안 보이므로 토스트로 알린다
          // (이슈 06). 지켜보는 중(캔버스 탭)에는 결과가 곧 화면이라 침묵.
          if (tabRef.current !== "canvas") {
            setRunToast({
              kind: "done",
              message: "캔버스 실행 완료 — 결과가 준비됐습니다",
              action: "canvas",
            });
          }
          break;
        case "fatal":
          setRunError(event.message);
          if (event.node_id) {
            setNodeStatus((cur) => ({ ...cur, [event.node_id!]: "error" }));
            focusAndSelect(event.node_id);
          }
          setRunning(false);
          setNodeProgress(null);
          runHandleRef.current = null;
          if (tabRef.current !== "canvas") {
            setRunToast({
              kind: "error",
              message: `캔버스 실행 실패 — ${event.message}`,
              action: "canvas",
            });
          }
          break;
      }
    });
    runHandleRef.current = handle;
  }, [
    nodes,
    edges,
    timeframe,
    library,
    focusAndSelect,
    referenceTime,
    wsKey,
    owner,
    orderPlacingNodes,
  ]);

  // 자동매매 활성화용 — 구조검증(validate.ts 재사용, Run과 동일)
  // 통과 시 캔버스 스펙. autotrade 정책(Trade 실테스트)은 백엔드 422.
  // reference_time은 안 박는다 — 스케줄러가 매 EOD today 기준 구동.
  const buildActivationSpec = useCallback((): ActivationSpec => {
    const issues = validatePipelineForRun(nodes, edges, library, { isOwner: owner });
    if (issues.length > 0) {
      return {
        issues: issues.map((i) => `[${i.nodeId}] ${i.reason}`),
      };
    }
    return { spec: buildPipelineSpec(nodes, edges, timeframe) };
  }, [nodes, edges, timeframe, library, owner]);

  const onCancel = useCallback(() => {
    runHandleRef.current?.cancel();
  }, []);

  // 결과 렌더가 throw하면 손상 가능한 결과를 캐시·상태에서 비워 새로고침마다
  // 재크래시하는 루프를 끊는다. 사용자에겐 배너로 안내.
  const onResultError = useCallback(() => {
    sessionStorage.removeItem(runResultKey());
    setRunResult(null);
    setRunError(
      "결과를 표시하는 중 오류가 발생해 캐시를 비웠습니다. 다시 실행해 주세요.",
    );
  }, []);

  // 언마운트 시 진행 중 WebSocket 정리
  useEffect(() => {
    return () => {
      runHandleRef.current?.close();
    };
  }, []);

  const canRun = nodes.length > 0 && !running;

  const runProgress = useMemo(() => {
    if (!running || nodes.length === 0) return null;
    const statuses = Object.values(nodeStatus);
    const done = statuses.filter((s) => s === "done").length;
    const failed = statuses.filter(
      (s) => s === "error" || s === "cancelled",
    ).length;
    return { done, failed, total: nodes.length };
  }, [running, nodes.length, nodeStatus]);

  // 메타 노드(백테스트)가 있으면 노드-카운트 진행은 무의미 — 메타의 일자
  // 진행이 곧 전체 진행 (ADR 0001 진행 표시 귀결).
  const hasMeta = useMemo(
    () =>
      nodes.some(
        (n) => (n.data as CanvasNodeData | undefined)?.category === "meta",
      ),
    [nodes],
  );

  const [settingsOpen, setSettingsOpen] = useState(false);
  // 채팅의 [연결 복구]로 연 경우 Claude 연결 섹션까지 스크롤 (이슈 12 C)
  const [settingsFocusAuth, setSettingsFocusAuth] = useState(false);
  // 설정 모달을 닫을 때마다 +1 — ChatPanel이 Claude 연결 상태를 다시 읽는다.
  // 재연결·검증은 저 모달 안에서만 일어나므로 채팅의 입력 차단이 풀릴 수 있는
  // 순간도 여기뿐이다 (감사 우려 2).
  const [authRefreshKey, setAuthRefreshKey] = useState(0);
  const [autotradeOpen, setAutotradeOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  // 사용자 관리 — 소유자 전용 (감사 D3)
  const [usersOpen, setUsersOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(true);

  // ── 자동매매 생존·상태 (감사 마찰 #10 · #6) ──────────────────────────────
  //
  // 헤더가 **스스로 말하게** 한다. 이전에는 라벨 없는 `📡` 하나가 정적으로
  // 놓여 있어서, 자동매매가 돌고 있는지 알려면 모달을 열어야 했다.
  //
  // 폴링 대상은 `/autotrade/status` 하나뿐이다 — SettingsStore 2키 + 로컬
  // 원장만 읽고 **KIS를 부르지 않는다**(모달이 열자마자 쏘던 잔고조회와
  // 다른 성격). 조회가 닿지 않는 것 자체가 신호다: 스케줄러는 백엔드
  // 프로세스 안에 살기 때문에, 응답이 없으면 자동매매도 멈춰 있다.
  const [autotradeStatus, setAutotradeStatus] = useState<AutotradeStatus | null>(
    null,
  );
  const [autotradeReachable, setAutotradeReachable] = useState(true);
  const [autotradeCheckedAt, setAutotradeCheckedAt] = useState<Date | null>(null);
  // 첫 응답 전에는 아무것도 단정하지 않는다 — "확인 전"을 "연결 끊김"으로
  // 잘못 찍는 것이 바로 감사가 최고 심각도로 꼽은 실패의 축소판이다.
  const [autotradeProbed, setAutotradeProbed] = useState(false);
  // 배지 문구의 "다음 실행"이 시각과 함께 굴러가도록 폴링마다 갱신.
  const [healthNow, setHealthNow] = useState(() => new Date());

  useEffect(() => {
    if (!owner) return;
    let cancelled = false;
    const poll = () => {
      setHealthNow(new Date());
      getAutotradeStatus()
        .then((s) => {
          if (cancelled) return;
          setAutotradeStatus(s);
          setAutotradeReachable(true);
          setAutotradeCheckedAt(new Date());
          setAutotradeProbed(true);
        })
        .catch(() => {
          if (cancelled) return;
          setAutotradeReachable(false);
          setAutotradeProbed(true);
        });
    };
    poll();
    // 60초 — "지금 살아 있나"를 묻는 주기로 충분하고, 조회가 가벼워 부담이
    // 없다. 모달 개폐(`autotradeOpen`)도 트리거라 활성화 직후 즉시 반영된다.
    const timer = window.setInterval(poll, 60_000);
    window.addEventListener("focus", poll);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", poll);
    };
  }, [owner, autotradeOpen]);

  const autotradeBadge = useMemo(
    () =>
      autotradeProbed
        ? deriveAutotradeBadge({
            status: autotradeStatus,
            reachable: autotradeReachable,
            checkedAt: autotradeCheckedAt,
            now: healthNow,
          })
        : null,
    [
      autotradeProbed,
      autotradeStatus,
      autotradeReachable,
      autotradeCheckedAt,
      healthNow,
    ],
  );

  // ── 패널 접기 / 리사이즈 (이슈 02 F항) ──────────────────────────────────
  const [panelLayout, setPanelLayout] = useState<PanelLayout>(loadPanelLayout);
  useEffect(() => {
    // 드래그 중 매 프레임 write를 막는 짧은 디바운스.
    const t = setTimeout(() => persistPanelLayout(panelLayout), 200);
    return () => clearTimeout(t);
  }, [panelLayout]);

  const layoutStyle = useMemo(
    () =>
      ({
        "--w-library": `${effectivePanelWidth(
          panelLayout.libraryWidth,
          panelLayout.libraryCollapsed,
        )}px`,
        "--w-sidebar": `${effectivePanelWidth(
          panelLayout.sidebarWidth,
          panelLayout.sidebarCollapsed,
        )}px`,
        "--w-chat": `${panelLayout.chatWidth}px`,
      }) as CSSProperties,
    [panelLayout],
  );

  // 경계 드래그 — 좌측은 커서 X, 우측은 화면 오른쪽 끝(채팅 패널 폭 제외) 기준.
  const startResize = useCallback(
    (panel: "library" | "sidebar") => (event: ReactPointerEvent<HTMLElement>) => {
      event.preventDefault();
      const chatOffset = chatOpen ? panelLayout.chatWidth : 0;
      const onMove = (e: PointerEvent) => {
        const raw =
          panel === "library"
            ? e.clientX
            : window.innerWidth - chatOffset - e.clientX;
        const width = clampPanelWidth(raw);
        setPanelLayout((prev) =>
          panel === "library"
            ? { ...prev, libraryWidth: width }
            : { ...prev, sidebarWidth: width },
        );
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        // 드래그 중 텍스트 선택 방지 해제
        document.body.style.userSelect = "";
      };
      document.body.style.userSelect = "none";
      event.currentTarget.setPointerCapture?.(event.pointerId);
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    },
    [chatOpen, panelLayout.chatWidth],
  );

  // 키보드 폭 조절 (WAI-ARIA separator 패턴) — 화살표 16px, Home/End는 최소/최대.
  const resizeByKey = useCallback(
    (panel: "library" | "sidebar") =>
      (event: ReactKeyboardEvent<HTMLElement>) => {
        const step = event.shiftKey ? 64 : 16;
        let delta: number | null = null;
        if (event.key === "ArrowLeft") delta = panel === "library" ? -step : step;
        else if (event.key === "ArrowRight")
          delta = panel === "library" ? step : -step;
        if (delta === null && event.key !== "Home" && event.key !== "End") return;
        event.preventDefault();
        setPanelLayout((prev) => {
          const current =
            panel === "library" ? prev.libraryWidth : prev.sidebarWidth;
          const next =
            event.key === "Home"
              ? PANEL_MIN_WIDTH
              : event.key === "End"
                ? PANEL_MAX_WIDTH
                : clampPanelWidth(current + (delta ?? 0));
          return panel === "library"
            ? { ...prev, libraryWidth: next }
            : { ...prev, sidebarWidth: next };
        });
      },
    [],
  );

  const toggleLibraryCollapsed = useCallback(
    () =>
      setPanelLayout((prev) => ({
        ...prev,
        libraryCollapsed: !prev.libraryCollapsed,
      })),
    [],
  );
  const toggleSidebarCollapsed = useCallback(
    () =>
      setPanelLayout((prev) => ({
        ...prev,
        sidebarCollapsed: !prev.sidebarCollapsed,
      })),
    [],
  );

  const isReadOnly = currentWorkspace?.namespace === "claude";
  // 신규 편집 조작(undo/redo/복제/붙여넣기/더블클릭 추가)의 공통 게이트.
  const canvasEditable = !isReadOnly && !running;

  // ── undo / redo (이슈 02 C항) ────────────────────────────────────────────
  // 히스토리는 ref가 진실, state는 버튼 활성화용 플래그만 — undo 직전
  // '대기 중 기록 flush'를 동기적으로 처리해야 해서 ref 미러가 필요하다.
  const historyRef = useRef<CanvasHistory>(EMPTY_HISTORY);
  const [historyFlags, setHistoryFlags] = useState({
    undo: false,
    redo: false,
  });
  const applyHistory = useCallback((next: CanvasHistory) => {
    historyRef.current = next;
    setHistoryFlags({ undo: canUndo(next), redo: canRedo(next) });
  }, []);

  // 현재 캔버스 미러 — 이벤트 핸들러가 최신 상태를 동기적으로 읽는다.
  const liveRef = useRef<CanvasSnapshot>({ nodes, edges });
  useEffect(() => {
    liveRef.current = { nodes, edges };
  });

  // 마지막 기록 시점의 상태(= 다음 기록에 쌓일 '직전 상태')와 그 구조 지문.
  // 초기값은 드래프트 복원분 — 갓 로드한 앱에서 undo가 활성화되지 않게
  // 캔버스 시드와 **같은 스냅샷**을 쓴다.
  const [initialBaseline] = useState(() => {
    const snapshot: CanvasSnapshot = {
      nodes: initialDraft?.nodes ?? [],
      edges: initialDraft?.edges ?? [],
    };
    return {
      snapshot,
      signature: structureSignature(snapshot.nodes, snapshot.edges),
    };
  });
  const baselineRef = useRef<CanvasSnapshot>(initialBaseline.snapshot);
  const baselineSigRef = useRef<string>(initialBaseline.signature);
  // undo/redo 적용분·캔버스 교체분은 기록하지 않는다.
  const skipRecordRef = useRef(false);
  const recordTimerRef = useRef<number | null>(null);

  const commitRecord = useCallback(() => {
    const live = liveRef.current;
    applyHistory(recordSnapshot(historyRef.current, baselineRef.current));
    baselineRef.current = live;
    baselineSigRef.current = structureSignature(live.nodes, live.edges);
  }, [applyHistory]);

  const cancelPendingRecord = useCallback(() => {
    if (recordTimerRef.current === null) return;
    window.clearTimeout(recordTimerRef.current);
    recordTimerRef.current = null;
  }, []);

  const flushPendingRecord = useCallback(() => {
    if (recordTimerRef.current === null) return;
    cancelPendingRecord();
    commitRecord();
  }, [cancelPendingRecord, commitRecord]);

  // 구조 변경(추가·삭제·이동·연결)만 400ms 디바운스로 1건 병합해 기록.
  // 파라미터 값 변경은 지문이 같아 baseline만 따라간다(스펙: 파라미터 undo는 범위 밖).
  // 전이 판정은 순수 함수 advanceHistory (canvas-history.test.ts로 고정).
  useEffect(() => {
    const sig = structureSignature(nodes, edges);
    const action = advanceHistory(sig, baselineSigRef.current, skipRecordRef.current);
    if (action === "skip") {
      skipRecordRef.current = false;
      cancelPendingRecord();
      baselineRef.current = { nodes, edges };
      baselineSigRef.current = sig;
      return;
    }
    if (action === "rebase") {
      // 디바운스 창 안에서 구조가 baseline으로 되돌아왔다 — 기록할 편집이 없다.
      // (예약을 남기면 갓 로드한 앱에서 undo가 활성화되는 실버그)
      cancelPendingRecord();
      baselineRef.current = { nodes, edges };
      return;
    }
    cancelPendingRecord();
    recordTimerRef.current = window.setTimeout(() => {
      recordTimerRef.current = null;
      commitRecord();
    }, 400);
  }, [nodes, edges, commitRecord, cancelPendingRecord]);

  useEffect(() => {
    return () => {
      if (recordTimerRef.current !== null) {
        window.clearTimeout(recordTimerRef.current);
      }
    };
  }, []);

  // 스냅샷 적용 — 사라진 노드를 선택 중이었으면 선택 해제.
  const applySnapshot = useCallback((snapshot: CanvasSnapshot) => {
    skipRecordRef.current = true;
    setNodes(snapshot.nodes);
    setEdges(snapshot.edges);
    setSelectedId((cur) =>
      cur !== null && snapshot.nodes.some((n) => n.id === cur) ? cur : null,
    );
  }, []);

  const onUndo = useCallback(() => {
    if (!canvasEditable) return;
    flushPendingRecord();
    const step = undo(historyRef.current, liveRef.current);
    if (!step) return;
    applyHistory(step.history);
    applySnapshot(step.snapshot);
  }, [canvasEditable, flushPendingRecord, applyHistory, applySnapshot]);

  const onRedo = useCallback(() => {
    if (!canvasEditable) return;
    flushPendingRecord();
    const step = redo(historyRef.current, liveRef.current);
    if (!step) return;
    applyHistory(step.history);
    applySnapshot(step.snapshot);
  }, [canvasEditable, flushPendingRecord, applyHistory, applySnapshot]);

  // ── 복제 / 복사·붙여넣기 (이슈 02 D항) ──────────────────────────────────
  // 앱 내 메모리 클립보드 — 시스템 클립보드 연동은 범위 밖.
  const clipboardRef = useRef<Subgraph | null>(null);
  // 같은 클립보드를 연속으로 붙여넣을 때 겹치지 않게 오프셋을 누적한다.
  const pasteCountRef = useRef(0);

  /** 복제본을 캔버스에 추가하고 그것만 선택 상태로 만든다. */
  const insertClone = useCallback((clone: Subgraph) => {
    if (clone.nodes.length === 0) return;
    setNodes((nds) =>
      nds.map((n) => (n.selected ? { ...n, selected: false } : n)).concat(clone.nodes),
    );
    if (clone.edges.length > 0) setEdges((eds) => eds.concat(clone.edges));
    setSelectedId(clone.nodes[0].id);
  }, []);

  const onDuplicateSelection = useCallback(() => {
    if (!canvasEditable) return;
    const live = liveRef.current;
    const selectedIds = live.nodes.filter((n) => n.selected).map((n) => n.id);
    if (selectedIds.length === 0) return;
    insertClone(cloneSubgraph(live, selectedIds, DUPLICATE_OFFSET));
  }, [canvasEditable, insertClone]);

  // 복사는 read-only·실행 중에도 허용 — 캔버스를 바꾸지 않는 읽기 조작이고,
  // claude/* 참조 캔버스의 조각을 내 캔버스로 옮기는 워크플로가 자연스럽다.
  // 막는 것은 붙여넣기(canvasEditable)뿐.
  const onCopySelection = useCallback(() => {
    const live = liveRef.current;
    const selectedIds = live.nodes.filter((n) => n.selected).map((n) => n.id);
    if (selectedIds.length === 0) return;
    // 복사 시점의 그래프 조각을 그대로 보관 — 이후 원본이 바뀌어도 영향 없다.
    clipboardRef.current = {
      nodes: live.nodes.filter((n) => n.selected),
      edges: live.edges.filter(
        (e) => selectedIds.includes(e.source) && selectedIds.includes(e.target),
      ),
    };
    pasteCountRef.current = 0;
  }, []);

  const onPaste = useCallback(() => {
    if (!canvasEditable) return;
    const clip = clipboardRef.current;
    if (!clip || clip.nodes.length === 0) return;
    pasteCountRef.current += 1;
    const step = pasteCountRef.current;
    // 채번은 현재 캔버스 + 클립보드 ID 합집합 기준. 복사 후 원본을 지웠어도
    // 옛 ID가 되살아나지 않는다. 클립보드 노드가 캔버스에 그대로 있는 경우
    // 중복 선택되지 않도록 캔버스 쪽에서 같은 ID를 제외한다.
    const live = liveRef.current;
    const clipIds = clip.nodes.map((n) => n.id);
    const clipIdSet = new Set(clipIds);
    const clone = cloneSubgraph(
      {
        nodes: [...live.nodes.filter((n) => !clipIdSet.has(n.id)), ...clip.nodes],
        edges: clip.edges,
      },
      clipIds,
      { x: DUPLICATE_OFFSET.x * step, y: DUPLICATE_OFFSET.y * step },
    );
    insertClone(clone);
  }, [canvasEditable, insertClone]);

  // 전역 단축키 — 입력 포커스·모달 열림 중에는 동작하지 않는다.
  //
  // **App이 아는 모달만 세면 새는 자리가 생긴다** (감사 F-4): `NodeInfoModal`은
  // `LibraryPanel`이 소유해서 이 계산에 없었고, 열어 둔 채 `?`를 누르면 단축키
  // 모달이 그 위에 겹쳐 열렸다(dialog 2개 동시). 그래서 소유 관계를 묻는 대신
  // **열린 모달 자신이 등록한 수**를 본다 — 아래 OR은 그 등록이 붙기 전(같은
  // 커밋의 다른 모달)에도 잠기게 두는 안전망이다.
  const anyModalOpen = useAnyModalOpen();
  const modalOpen =
    anyModalOpen ||
    settingsOpen ||
    autotradeOpen ||
    tradeMonitorOpen ||
    shortcutsOpen ||
    usersOpen;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (modalOpen || isTypingTarget(e.target)) return;
      // '?' — 입력 포커스가 아닐 때 단축키 목록 (Shift+/ 조합이라 모디파이어 검사 전).
      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen(true);
        return;
      }
      if (!(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        e.preventDefault();
        onUndo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        e.preventDefault();
        onRedo();
      } else if (key === "d") {
        e.preventDefault();
        onDuplicateSelection();
      } else if (key === "c") {
        onCopySelection();
      } else if (key === "v") {
        onPaste();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    modalOpen,
    onUndo,
    onRedo,
    onDuplicateSelection,
    onCopySelection,
    onPaste,
  ]);

  // 캔버스 통째 교체(워크스페이스 로드·draft 반영·삭제) — 히스토리를 버린다.
  // 남겨두면 '다른 캔버스의 상태'로 되돌아가는 위험한 undo가 된다.
  const resetHistory = useCallback(() => {
    cancelPendingRecord();
    skipRecordRef.current = true;
    applyHistory(EMPTY_HISTORY);
  }, [applyHistory, cancelPendingRecord]);

  // 워크스페이스 불러오기 — dirty modal confirm → API GET → 캔버스 갱신 → 결과 캐시 clear.
  const handleLoadWorkspace = useCallback(
    async (ref: WorkspaceRef) => {
      // 실행 중 wsKey 변경 차단 — 진행 중 스트림이 새 캔버스 슬롯을 오염시킨다.
      if (running) {
        window.alert(
          "실행 중에는 캔버스를 전환할 수 없습니다. 먼저 중지해 주세요.",
        );
        return;
      }
      if (nodes.length > 0) {
        const ok = window.confirm(
          `현재 드래프트가 사라집니다 (저장 안 됨).\n\n` +
            `${ref.namespace}/${ref.name}를 불러올까요?`,
        );
        if (!ok) return;
      }
      try {
        const ws = await getWorkspace(ref.namespace, ref.name);
        const {
          nodes: newNodes,
          edges: newEdges,
          timeframe: newTimeframe,
        } = pipelineSpecToCanvas(ws.spec, library);
        resetHistory(); // 다른 캔버스로 교체 — 이전 캔버스로 되돌아가는 undo 방지
        setNodes(newNodes);
        setEdges(newEdges);
        setTimeframe(newTimeframe);
        setSelectedId(null);
        setRunResult(null); // stale
        setNodeStatus({});
        setNodeRows({});
        setCurrentWorkspace(ref);
        setAiModifiedBadge(false); // 다른 워크스페이스 로드 시 배지 해제
      } catch (e) {
        setRunError(`워크스페이스 불러오기 실패: ${(e as Error).message}`);
      }
    },
    [running, nodes.length, library, resetHistory],
  );

  // 현재 드래프트 → user/<name> 워크스페이스로 저장 (이름 prompt).
  const handleSaveDraft = useCallback(
    async (name: string) => {
      // 실행 중 wsKey 변경 차단 — 진행 중 스트림이 새 캔버스 슬롯을 오염시킨다.
      if (running) {
        window.alert(
          "실행 중에는 캔버스를 저장할 수 없습니다. 먼저 중지해 주세요.",
        );
        return;
      }
      try {
        const spec = buildPipelineSpec(nodes, edges, timeframe);
        await putWorkspace("user", name, { spec });
        setCurrentWorkspace({ namespace: "user", name });
        setWorkspaceRefreshKey((k) => k + 1);
      } catch (e) {
        setRunError(`워크스페이스 저장 실패: ${(e as Error).message}`);
      }
    },
    [running, nodes, edges, timeframe],
  );

  // 워크스페이스 삭제 (감사 D2 — 백엔드 DELETE는 있었는데 호출부가 없었다).
  //
  // **열려 있는 캔버스를 지웠을 때**: 화면도 비우고 드래프트(빈 캔버스)로
  // 돌아간다. 근거 셋 —
  //  1. 외부 삭제 경로(handleWorkspaceEvent의 workspace_deleted·isCurrent)가
  //     이미 정확히 그렇게 한다. 내 삭제만 다르게 만들려면 "내가 낸 이벤트"를
  //     억제해야 하고, DELETE 응답과 WS 이벤트 사이에 경쟁 상태가 생겨 결과가
  //     비결정적이 된다. 같은 결말로 모으면 어느 쪽이 먼저 와도 같다.
  //  2. 그래프를 화면에 남기면 currentWorkspace===null인 draft 미러가 그 내용을
  //     서버 draft로 되밀어, 지운 것이 되살아난 것처럼 보인다.
  //  3. 확인 대화상자가 "화면의 캔버스도 함께 비워집니다"를 미리 말한다.
  const handleDeleteWorkspace = useCallback(
    async (ref: WorkspaceRef) => {
      if (running) {
        window.alert(
          "실행 중에는 캔버스를 삭제할 수 없습니다. 먼저 중지해 주세요.",
        );
        return;
      }
      try {
        await deleteWorkspace(ref.namespace, ref.name);
      } catch (e) {
        setRunError(`워크스페이스 삭제 실패: ${(e as Error).message}`);
        return;
      }
      setWorkspaceRefreshKey((k) => k + 1);
      const isCurrent =
        currentWorkspace?.namespace === ref.namespace &&
        currentWorkspace?.name === ref.name;
      if (isCurrent) {
        resetHistory();
        setNodes([]);
        setEdges([]);
        setTimeframe("D");
        setSelectedId(null);
        setRunResult(null);
        setNodeStatus({});
        setNodeRows({});
        setCurrentWorkspace(null);
      }
    },
    [running, currentWorkspace, resetHistory],
  );

  // ── slice 3: 워크스페이스 실시간 push (ADR 0007 결정 5번) ──
  // 토스트 — 단일 슬롯 (다중 갱신은 최근만 표시, 1인용 도구 노이즈 회피).
  const [toast, setToast] = useState<{
    event: WorkspaceEvent;
    variant: ToastVariant;
  } | null>(null);

  // 현재 워크스페이스 그대로 재로드 — dirty confirm skip (이미 보고 있던 것이라).
  const reloadCurrentWorkspaceSilently = useCallback(
    async (ref: WorkspaceRef) => {
      try {
        const ws = await getWorkspace(ref.namespace, ref.name);
        const {
          nodes: newNodes,
          edges: newEdges,
          timeframe: newTimeframe,
        } = pipelineSpecToCanvas(ws.spec, library);
        resetHistory();
        setNodes(newNodes);
        setEdges(newEdges);
        setTimeframe(newTimeframe);
        setRunResult(null);
        setNodeStatus({});
        setNodeRows({});
        setAiModifiedBadge(false); // 토스트 [다시 로드]·자동 리로드·배지 [새로고침] 모든 경로 정리
      } catch (e) {
        setRunError(`외부 갱신 재로드 실패: ${(e as Error).message}`);
      }
    },
    [library, resetHistory],
  );

  // 이벤트 핸들러 — 현재 보고 있는 워크스페이스인지에 따라 분기 (그릴 5).
  const handleWorkspaceEvent = useCallback(
    (event: WorkspaceEvent) => {
      const isCurrent =
        currentWorkspace?.namespace === event.namespace &&
        currentWorkspace?.name === event.name;
      // LIST 새로고침 — 드롭다운 표시 항상 최신화
      setWorkspaceRefreshKey((k) => k + 1);
      if (event.type === "workspace_deleted") {
        // 삭제 — 현재 보던 거면 캔버스 비우고 알림, 아니면 토스트만.
        // 실행 중 외부 삭제로 wsKey가 바뀌는 엣지는 미가드 — ADR 0007상 외부
        // 세션이 user/* 삭제 불가라 실질 발생 불가, ownedKeyRef가 부분 방어.
        if (isCurrent) {
          resetHistory();
          setNodes([]);
          setEdges([]);
          setTimeframe("D");
          setRunResult(null);
          setCurrentWorkspace(null);
        }
        setToast({ event, variant: "open" });
        return;
      }
      // upsert
      if (isCurrent) {
        if (event.namespace === "user") {
          // 사용자 편집 중일 가능성 — 자동 덮어쓰기 X, 토스트 "다시 로드"
          setToast({ event, variant: "reload" });
        } else {
          // claude/* — read-only라 사용자 편집 없음, 자동 갱신
          void reloadCurrentWorkspaceSilently({
            namespace: event.namespace,
            name: event.name,
          });
        }
      } else {
        // 다른 ns/워크스페이스 — 토스트 (열기 클릭으로 로드 가능)
        setToast({ event, variant: "open" });
      }
    },
    [currentWorkspace, reloadCurrentWorkspaceSilently, resetHistory],
  );

  // 두 namespace 모두 구독 — 어느 ns의 어느 워크스페이스가 갱신됐는지 즉시 인지.
  useEffect(() => {
    const subUser = subscribeWorkspaces("user", handleWorkspaceEvent);
    const subClaude = subscribeWorkspaces("claude", handleWorkspaceEvent);
    return () => {
      subUser.close();
      subClaude.close();
    };
  }, [handleWorkspaceEvent]);

  // [내 캔버스로 복제] — 현재 claude/* 워크스페이스를 user/<auto-name>으로 복제.
  // 충돌 시 자동 suffix (-2, -3 ...) + alert로 결과 이름 안내.
  const handleCloneFromClaude = useCallback(async () => {
    // 실행 중 wsKey 변경 차단 — 진행 중 스트림이 새 캔버스 슬롯을 오염시킨다.
    if (running) {
      window.alert(
        "실행 중에는 캔버스를 복제할 수 없습니다. 먼저 중지해 주세요.",
      );
      return;
    }
    if (currentWorkspace?.namespace !== "claude") return;
    try {
      const userEntries = await listWorkspaces("user");
      const userNames = userEntries.map((w) => w.name);
      const newName = nextAvailableName(currentWorkspace.name, userNames);
      const spec = buildPipelineSpec(nodes, edges, timeframe);
      await putWorkspace("user", newName, { spec });
      setCurrentWorkspace({ namespace: "user", name: newName });
      setWorkspaceRefreshKey((k) => k + 1);
      window.alert(`user/${newName}로 복제했습니다. 이제 편집 가능합니다.`);
    } catch (e) {
      setRunError(`복제 실패: ${(e as Error).message}`);
    }
  }, [running, currentWorkspace, nodes, edges, timeframe]);

  // ── ChatPanel 콜백 ──────────────────────────────────────────────────────────

  // 서버 draft 미러를 캔버스에 적용 — AI draft 수정 반영 경로 (이슈 02).
  const applyDraftFromServer = useCallback(async () => {
    try {
      const mirror = await getDraft();
      if (mirror === null) return; // 미러 없음 — 반영할 것 없음
      const {
        nodes: newNodes,
        edges: newEdges,
        timeframe: newTimeframe,
      } = pipelineSpecToCanvas(mirror.spec, library);
      resetHistory();
      setNodes(newNodes);
      setEdges(newEdges);
      setTimeframe(newTimeframe);
      setSelectedId(null);
      setRunResult(null);
      setNodeStatus({});
      setNodeRows({});
      setAiModifiedBadge(false);
    } catch (e) {
      setRunError(`draft 반영 실패: ${(e as Error).message}`);
    }
  }, [library, resetHistory]);

  // ChatPanel [열기] 행동 카드 → 워크스페이스 캔버스 로드.
  // dirty confirm 포함 (handleLoadWorkspace 재사용). draft 카드는 draft 캔버스로
  // 전환 후 서버 미러 적용.
  const handleChatOpenWorkspace = useCallback(
    (ns: string, name: string) => {
      if (ns === "draft") {
        if (running) {
          window.alert(
            "실행 중에는 캔버스를 전환할 수 없습니다. 먼저 중지해 주세요.",
          );
          return;
        }
        // 다른 워크스페이스를 보던 중이면 캔버스 교체 확인 (미저장 편집 보호)
        if (currentWorkspace !== null && nodes.length > 0) {
          const ok = window.confirm(
            "AI가 수정한 draft를 캔버스에 반영할까요? 현재 캔버스 표시가 대체됩니다.",
          );
          if (!ok) return;
        }
        setCurrentWorkspace(null);
        void applyDraftFromServer();
        return;
      }
      void handleLoadWorkspace({ namespace: ns as "user" | "claude", name });
    },
    [handleLoadWorkspace, running, currentWorkspace, nodes.length, applyDraftFromServer],
  );

  // ChatPanel workspace_written 이벤트 → 배지 세팅 or 토스트.
  const handleWorkspaceWritten = useCallback(
    (ns: string, name: string) => {
      // draft 미러 쓰기 — draft 캔버스를 보는 중이면 배지, 아니면 채팅
      // 액션 카드의 [열기]가 안내 채널 (토스트는 ns/name 전제라 생략).
      if (ns === "draft") {
        if (currentWorkspace === null) setAiModifiedBadge(true);
        return;
      }
      const namespace = ns as "user" | "claude";
      const isCurrent =
        currentWorkspace?.namespace === namespace &&
        currentWorkspace?.name === name;
      if (isCurrent) {
        // 현재 열린 워크스페이스 수정 — 배지 표시 (자동 새로고침 X, 미저장 편집 보호)
        setAiModifiedBadge(true);
        setToast({
          event: {
            type: "workspace_upserted",
            namespace,
            name,
            updated_at: new Date().toISOString(),
          },
          variant: "reload",
        });
      } else {
        // 다른 워크스페이스 — 토스트 "열기"로 확인 안내
        setToast({
          event: {
            type: "workspace_upserted",
            namespace,
            name,
            updated_at: new Date().toISOString(),
          },
          variant: "open",
        });
      }
    },
    [currentWorkspace],
  );

  // 배지 [새로고침] — 현재 캔버스 재로드 + 배지 해제 (draft면 서버 미러 적용).
  // 실행 중 캔버스 교체 차단 — 진행 중 스트림이 노드 상태를 오염 (리뷰 확정).
  const handleAiBadgeRefresh = useCallback(() => {
    if (running) {
      window.alert(
        "실행 중에는 캔버스를 갱신할 수 없습니다. 먼저 중지해 주세요.",
      );
      return;
    }
    if (!currentWorkspace) {
      void applyDraftFromServer(); // 성공 시 배지 해제 포함
      return;
    }
    setAiModifiedBadge(false);
    void reloadCurrentWorkspaceSilently(currentWorkspace);
  }, [running, currentWorkspace, reloadCurrentWorkspaceSilently, applyDraftFromServer]);

  // currentWorkspace 문자열 ("ns/name") — ChatPanel prop.
  // wsKey와 달리 드래프트를 undefined로 표현 (ChatPanel은 "캔버스 없음" 의미).
  const currentWorkspaceStr = currentWorkspace ? wsKey : undefined;

  /** 탭 전환 — 캔버스는 처음 들어갈 때 마운트하고, 그 뒤로는 숨기기만 한다.
   *  채팅 두 자리(도킹·연구실)는 캔버스·연구실 중 **먼저** 들어가는 탭에서
   *  함께 마련한다 — 아직 안 가본 쪽 탭으로 넘어갈 때도 자리가 이미 있어야
   *  ChatPanel이 안 끊긴다. */
  const selectTab = (next: MainTab) => {
    setTab(next);
    if (next === "canvas") setCanvasMounted(true);
    if (next === "canvas" || next === "lab") setChatInfraMounted(true);
    if (next === "lab") setLabGraphMounted(true);
  };
  /** 캔버스 영역(라이브러리·캔버스·사이드바·AI 패널)에 붙는 숨김 클래스. */
  const hideCanvas = canvasTab ? "" : ` ${styles.hiddenArea}`;
  /** 도킹 채팅 자리는 캔버스 탭 + chatOpen일 때만 보인다 — chatOpen을 끄면
   *  ChatPanel 자체가 언마운트되므로(아래) 빈 칸만 남지 않게 자리도 숨긴다. */
  const chatDockVisible = canvasTab && chatOpen;

  // 채팅 DOM 노드를 tab이 바뀔 때마다 알맞은 자리로 옮긴다 — container가
  // 고정이라 React는 이 이동을 모르고(reconciliation 밖), ChatPanel은 계속
  // 같은 파이버로 남는다. 커밋 직후(paint 전) 옮겨야 자리 이동이 안 보인다.
  useLayoutEffect(() => {
    const target =
      tab === "lab" ? labChatPlaceholderRef.current : dockChatPlaceholderRef.current;
    target?.appendChild(chatHost);
  }, [tab, chatHost, chatInfraMounted]);

  return (
    <div
      className={`${styles.layout}${
        chatOpen && canvasTab ? ` ${styles.layoutWithChat}` : ""
      }`}
      style={layoutStyle}
    >
      <SettingsModal
        open={settingsOpen}
        onClose={() => {
          setSettingsOpen(false);
          setSettingsFocusAuth(false);
          setAuthRefreshKey((k) => k + 1);
        }}
        focusClaudeAuth={settingsFocusAuth}
      />
      {/* 자동매매는 거래 평면 — 멤버에겐 **아예 마운트하지 않는다** (이슈 15 E항).
          비활성 버튼을 남기지 않는 이유: 소유자의 증권 계좌는 권한을 요청해서
          열리는 종류가 아니라 영구히 남의 것이다. "언젠가 될지도"를 암시하는
          잿빛 버튼보다 없는 편이 정직하다. */}
      {owner && (
        <AutotradeModal
          open={autotradeOpen}
          onClose={() => setAutotradeOpen(false)}
          buildActivationSpec={buildActivationSpec}
          /* 저장한 캔버스만 이름이 있다 — 초안은 `undefined`(이름 없음). */
          canvasKey={currentWorkspaceStr}
        />
      )}
      <ShortcutsModal
        open={shortcutsOpen}
        onClose={() => setShortcutsOpen(false)}
      />
      {/* 사용자 관리 — 소유자 전용 (감사 D3). 자동매매 모달과 같은 규칙으로
          **멤버에겐 아예 마운트하지 않는다**: 권한을 요청해서 열리는 화면이
          아니라 소유자의 것이다. 인가의 진짜 판정은 서버가 한다. */}
      {owner && (
        <UsersModal open={usersOpen} onClose={() => setUsersOpen(false)} />
      )}
      {/* 실행 이력은 임의의 과거 JSONL을 그리는 **최저신뢰 입력**이다 — 옛 스키마의
          런 하나가 throw하면 전역 폴백까지 내려가 캔버스째 사라진다. 여기서 끊는다.
          resetKeys에 open을 넣어 닫았다 열면 다시 시도한다. */}
      <ResultErrorBoundary
        resetKeys={[tradeMonitorOpen, wsKey]}
        fallback={
          <RunHistoryFallback
            open={tradeMonitorOpen}
            onClose={() => setTradeMonitorOpen(false)}
          />
        }
      >
        <RunHistoryModal
          open={tradeMonitorOpen}
          onClose={() => setTradeMonitorOpen(false)}
          workspaceKey={wsKey}
          running={running}
          lastRunAt={lastRunAt}
          partialTrades={partialTrades}
          dailyNodeCounts={dailyNodeCounts}
          canvasNodes={nodes}
          canvasEdges={edges}
          library={library}
        />
      </ResultErrorBoundary>
      <header className={styles.header}>
        <h1 className={styles.title}>swing-trader</h1>
        {/* 조종석 ↔ 작업장. 멤버에게는 상황판이 없어 탭도 없다 — 잿빛 탭을
            남기면 "언젠가 열릴 것"을 암시하는데, 거래 평면은 소유자의 계좌라
            그런 날이 오지 않는다 (자동매매 버튼과 같은 판단). */}
        {owner && (
          <nav className={styles.tabs} aria-label="화면 전환">
            <button
              type="button"
              className={`${styles.tab}${tab === "cockpit" ? ` ${styles.tabActive}` : ""}`}
              onClick={() => selectTab("cockpit")}
              aria-current={tab === "cockpit" ? "page" : undefined}
              title="오늘의 상황판 — 계좌·보유·주문·자동매매·시황·알림"
            >
              오늘
            </button>
            <button
              type="button"
              className={`${styles.tab}${canvasTab ? ` ${styles.tabActive}` : ""}`}
              onClick={() => selectTab("canvas")}
              aria-current={canvasTab ? "page" : undefined}
              title="캔버스 — 노드 라이브러리 · 파라미터 · 결과 · AI 조수"
            >
              캔버스
            </button>
            <button
              type="button"
              className={`${styles.tab}${tab === "lab" ? ` ${styles.tabActive}` : ""}`}
              onClick={() => selectTab("lab")}
              aria-current={tab === "lab" ? "page" : undefined}
              title="연구실 — AI와 대화하며 스펙을 쓰고 백테스트를 돌립니다"
            >
              연구실
            </button>
          </nav>
        )}
        {(running || preparing) && (
          <div className={styles.headerProgress}>
            {!running ? (
              // 클릭 직후 커버리지 점검 창(이슈 05) — 이전 에러를 지운 자리에
              // 아무 표시도 없으면 "눌렀는데 반응이 없다"가 된다.
              <div className={styles.progressLabel}>실행 준비 중…</div>
            ) : hasMeta ? (
              nodeProgress ? (
                <>
                  <div className={styles.progressLabel}>
                    백테스트 진행
                    {nodeProgress.label ? ` · ${nodeProgress.label}` : ""} ·{" "}
                    {nodeProgress.done}/{nodeProgress.total}{" "}
                    {nodeProgress.unit ?? "일"}
                  </div>
                  <div className={styles.progressTrack}>
                    <div
                      className={styles.progressBar}
                      style={{
                        width: `${
                          (nodeProgress.done / nodeProgress.total) * 100
                        }%`,
                      }}
                    />
                  </div>
                </>
              ) : (
                <div className={styles.progressLabel}>실행 준비 중…</div>
              )
            ) : runProgress ? (
              <>
                <div className={styles.progressLabel}>
                  {runProgress.done}/{runProgress.total} 노드 완료
                  {runProgress.failed > 0 &&
                    ` · 실패 ${runProgress.failed}`}
                </div>
                <div className={styles.progressTrack}>
                  <div
                    className={styles.progressBar}
                    style={{
                      width: `${
                        (runProgress.done / runProgress.total) * 100
                      }%`,
                    }}
                  />
                </div>
              </>
            ) : (
              <div className={styles.progressLabel}>실행 중…</div>
            )}
          </div>
        )}
        <div className={styles.headerActions}>
          {/* 현재 사용자 + 로그아웃 (이슈 13 E항) */}
          <UserMenu />
          {/* 캔버스에 매인 조작들 — 상황판 탭에서는 **대상이 화면에 없다**.
              남겨 두면 보이지 않는 캔버스를 저장하거나 되돌리게 된다.
              탭 하나로 전부 되돌아오므로 기능이 사라지는 것은 아니다. */}
          {canvasTab && (
            <>
              <WorkspaceMenu
                currentWorkspace={currentWorkspace}
                onLoad={handleLoadWorkspace}
                onSave={handleSaveDraft}
                onDelete={handleDeleteWorkspace}
                refreshKey={workspaceRefreshKey}
              />
              {aiModifiedBadge && (
                <span className={styles.aiBadge}>
                  AI가 수정함
                  <button
                    type="button"
                    className={styles.aiBadgeRefresh}
                    onClick={handleAiBadgeRefresh}
                    title="AI 수정사항을 캔버스에 반영"
                  >
                    새로고침
                  </button>
                </span>
              )}
              <button
                type="button"
                className={`${styles.settingsButton}${chatOpen ? ` ${styles.settingsButtonActive}` : ""}`}
                onClick={() => setChatOpen((v) => !v)}
                title="AI 조수 패널 열기/닫기"
                aria-label="AI 조수"
              >
                🤖 AI
              </button>
            </>
          )}
          {/* 자동매매 진입점 — 라벨 + 상태 배지 (감사 마찰 #6 · #19).
              이모지 하나로는 무엇인지도, 돌고 있는지도 읽을 수 없었다. */}
          {owner && (
            <>
              <button
                type="button"
                className={`${styles.settingsButton} ${styles.autotradeButton}${
                  autotradeBadge
                    ? ` ${styles[`tone-${autotradeBadge.tone}`]}`
                    : ""
                }`}
                onClick={() => setAutotradeOpen(true)}
                title={
                  autotradeBadge?.title ??
                  "자동매매 — 활성 스펙 · 주문 원장 · 모의 잔고"
                }
                aria-label="자동매매"
              >
                <span aria-hidden="true">📡</span>
                <span className={styles.autotradeLabel}>자동매매</span>
                {autotradeBadge && (
                  <span className={styles.autotradeBadge}>
                    {autotradeBadge.text}
                  </span>
                )}
              </button>
              {autotradeBadge?.hint && (
                <span
                  className={`${styles.scheduleHint} ${
                    styles[`tone-${autotradeBadge.tone}`]
                  }`}
                  title={autotradeBadge.title}
                >
                  {autotradeBadge.hint}
                </span>
              )}
            </>
          )}
          {owner && (
            <button
              type="button"
              className={styles.settingsButton}
              onClick={() => setUsersOpen(true)}
              title="사용자 관리 — 멤버 계정 추가·비활성화·삭제 (소유자 전용)"
              aria-label="사용자 관리"
            >
              👥
            </button>
          )}
          <button
            type="button"
            className={styles.settingsButton}
            onClick={() => setTradeMonitorOpen(true)}
            title="실행 이력 · 모니터 — 라이브 스트림 + 과거 런 재열람"
            aria-label="실행 이력 · 모니터"
          >
            📈
          </button>
          <button
            type="button"
            className={styles.settingsButton}
            onClick={() => {
              setSettingsFocusAuth(false); // 일반 진입 — 맨 위부터
              setSettingsOpen(true);
            }}
            title="설정"
            aria-label="설정"
          >
            ⚙
          </button>
          {canvasTab && (
            <>
              <button
                type="button"
                className={styles.settingsButton}
                onClick={onAutoArrange}
                disabled={isReadOnly || nodes.length === 0}
                title="노드 자동 정렬 (grid 재배치)"
                aria-label="노드 정렬"
              >
                ⇥
              </button>
              <button
                type="button"
                className={styles.settingsButton}
                onClick={onUndo}
                disabled={!canvasEditable || !historyFlags.undo}
                title={historyFlags.undo ? "되돌리기 (Ctrl+Z)" : "되돌릴 편집 없음"}
                aria-label="되돌리기"
              >
                ↶
              </button>
              <button
                type="button"
                className={styles.settingsButton}
                onClick={onRedo}
                disabled={!canvasEditable || !historyFlags.redo}
                title={
                  historyFlags.redo ? "다시 실행 (Ctrl+Shift+Z)" : "다시 실행할 편집 없음"
                }
                aria-label="다시 실행"
              >
                ↷
              </button>
            </>
          )}
          {/* 실행 봉 단위 셀렉터 (ADR 0013/0014 S5) — 엔진이 실제 실행 가능한
              값만 노출. 미지원 스펙을 만들 수 없어야 정직하다. */}
          <label
            className={`${styles.refTime}${canvasTab ? "" : ` ${styles.hiddenArea}`}`}
            title={
              timeframe === "D"
                ? "실행 봉 단위 — 일봉: 하루 1스텝(장마감 확정 판정, 익일 진입)"
                : "실행 봉 단위 — 15분봉: 관심종목 한정, 타점에 분봉 노드 필요, 기본은 세션 마감 강제청산(하룻밤 미보유)"
            }
          >
            <span className={styles.refTimeLabel}>봉</span>
            <select
              value={timeframe}
              onChange={(e) => setTimeframe(e.target.value)}
              className={styles.refTimeInput}
              disabled={isReadOnly}
              aria-label="실행 봉 단위"
            >
              {SUPPORTED_TIMEFRAMES.map((tf) => (
                <option key={tf} value={tf}>
                  {TIMEFRAME_LABELS[tf] ?? tf}
                </option>
              ))}
            </select>
          </label>
          <label
            className={`${styles.refTime}${canvasTab ? "" : ` ${styles.hiddenArea}`}`}
          >
            <span className={styles.refTimeLabel}>기준일</span>
            <input
              type="date"
              value={referenceTime}
              onChange={(e) => setReferenceTime(e.target.value)}
              className={styles.refTimeInput}
              title="비우면 오늘 기준 (Live 모드). KRX 외국인/기관 데이터는 과거 영업일 필요."
            />
            {referenceTime && (
              <button
                type="button"
                onClick={() => setReferenceTime("")}
                className={styles.refTimeClear}
                title="기준일 초기화 (Live)"
              >
                ✕
              </button>
            )}
          </label>
          {/* 실행 중이면 **어느 탭에서도** 중지할 수 있다 — 돌고 있는 것을
              멈추는 수단이 탭 뒤에 숨으면 안 된다. 시작은 캔버스에서만. */}
          {running ? (
            <button
              className={`${styles.runButton} ${styles.cancelButton}`}
              onClick={onCancel}
            >
              중지
            </button>
          ) : canvasTab ? (
            // 실주문 실행은 버튼부터 다르다 (감사 마찰 #3) — 같은 파란 버튼이
            // 시뮬과 실주문 양쪽을 눌러 왔다.
            <button
              className={`${styles.runButton}${
                orderPlacingRun ? ` ${styles.orderRunButton}` : ""
              }`}
              onClick={onRun}
              disabled={!canRun}
              title={
                orderPlacingRun
                  ? "이 캔버스에는 실주문 Trade 노드가 있습니다 — 실행하면 증권사에 실제 주문이 전송됩니다"
                  : "파이프라인 실행 (시뮬레이션)"
              }
            >
              {runButtonLabel(orderPlacingRun)}
            </button>
          ) : null}
        </div>
      </header>

      {/* 오늘의 상황판 — 헤더 아래 전 폭. 캔버스 트랙(라이브러리·사이드바)이
          숨어 있어도 열 자체는 남으므로 **모든 열을 가로질러** 배치한다. */}
      {tab === "cockpit" && (
        <div className={styles.cockpitArea}>
          <CockpitView />
        </div>
      )}

      {/* 연구실 — 대화가 주인공, 오른쪽은 거울(그래프 + 결과)이 따라 붙는다
          (Task 8). 대화는 캔버스 탭과 **같은 캔버스 키 스레드**(currentWorkspaceStr)
          를 쓴다 — 새 스레드를 만들지 않는다(R2). 실험 목록은 새 엔드포인트가
          아니라 RunHistoryModal과 같은 GET /run-history(R1).
          채팅 자리(chatSlot)는 캔버스·연구실 둘 중 먼저 들어간 탭에서 함께
          마련한 자리라 `chatInfraMounted` 기준으로 마운트한다 — `tab === "lab"`만
          보면 아직 안 가본 연구실로 처음 넘어가는 순간 자리가 없어 ChatPanel이
          끊긴다(리뷰 Critical). 그래프 거울은 fitView 때문에 실제로 보일 때만
          안전해 `labGraphMounted`로 따로 늦춘다. */}
      {owner && chatInfraMounted && (
        <div
          className={`${styles.labArea}${tab === "lab" ? "" : ` ${styles.hiddenArea}`}`}
        >
          <LabView
            runs={labRuns}
            runsStatus={labRunsStatus}
            runsError={labRunsError}
            selectedRun={selectedLabRun}
            runCountThisSession={labRunCountThisSession}
            onSelectRun={handleSelectLabRun}
            showActiveRun={tab === "lab"}
            onRunCompleted={handleActiveRunCompleted}
            chatSlot={
              <div ref={labChatPlaceholderRef} className={styles.chatHostFill} />
            }
            graphSlot={
              labGraphMounted ? (
                <ReactFlowProvider>
                  <PipelineCanvas
                    library={library}
                    nodes={labMirrorNodes}
                    edges={labMirrorEdges}
                    nodeStatus={nodeStatus}
                    nodeRows={nodeRows}
                    onNodesChange={onLabMirrorNodesChange}
                    onEdgesChange={onLabMirrorEdgesChange}
                    onAddNode={labMirrorNoop}
                    onConnect={labMirrorNoop}
                    onSelectionChange={labMirrorNoop}
                    readOnly
                  />
                </ReactFlowProvider>
              ) : null
            }
          />
        </div>
      )}

      {/* 캔버스 평면 — 처음 캔버스 탭에 들어갈 때 마운트하고, 그 뒤로는 탭이
          바뀌어도 **숨기기만** 한다(뷰포트·패널 상태 보존). */}
      {canvasMounted && (
      <aside
        className={`${styles.library}${
          panelLayout.libraryCollapsed ? ` ${styles.collapsedPanel}` : ""
        }${hideCanvas}`}
      >
        {panelLayout.libraryCollapsed ? (
          <button
            type="button"
            className={styles.expandStrip}
            onClick={toggleLibraryCollapsed}
            title="노드 라이브러리 펼치기"
            aria-label="노드 라이브러리 펼치기"
          >
            »
          </button>
        ) : (
          <>
            <div className={`${styles.libraryHeader} ${styles.panelHeader}`}>
              <h2 className={styles.sectionTitle}>노드 라이브러리</h2>
              <button
                type="button"
                className={styles.collapseButton}
                onClick={toggleLibraryCollapsed}
                title="라이브러리 접기"
                aria-label="라이브러리 접기"
              >
                «
              </button>
            </div>
            <LibraryPanel />
          </>
        )}
      </aside>
      )}
      {canvasMounted && canvasTab && !panelLayout.libraryCollapsed && (
        <div
          className={`${styles.resizer} ${styles.resizerLibrary}`}
          style={{ left: panelLayout.libraryWidth }}
          onPointerDown={startResize("library")}
          onKeyDown={resizeByKey("library")}
          role="separator"
          tabIndex={0}
          aria-orientation="vertical"
          aria-label="라이브러리 폭 조절 (←/→, Home/End)"
          aria-valuenow={panelLayout.libraryWidth}
          aria-valuemin={PANEL_MIN_WIDTH}
          aria-valuemax={PANEL_MAX_WIDTH}
        />
      )}
      {canvasMounted && canvasTab && !panelLayout.sidebarCollapsed && (
        <div
          className={`${styles.resizer} ${styles.resizerSidebar}`}
          style={{
            right:
              panelLayout.sidebarWidth + (chatOpen ? panelLayout.chatWidth : 0),
          }}
          onPointerDown={startResize("sidebar")}
          onKeyDown={resizeByKey("sidebar")}
          role="separator"
          tabIndex={0}
          aria-orientation="vertical"
          aria-label="사이드바 폭 조절 (←/→, Home/End)"
          aria-valuenow={panelLayout.sidebarWidth}
          aria-valuemin={PANEL_MIN_WIDTH}
          aria-valuemax={PANEL_MAX_WIDTH}
        />
      )}

      {canvasMounted && (
      <main className={`${styles.canvas}${hideCanvas}`}>
        {isReadOnly && (
          <div className={styles.readOnlyBanner}>
            <span>
              📖 Claude 워크스페이스 (read-only) ·{" "}
              <strong>
                {currentWorkspace?.namespace}/{currentWorkspace?.name}
              </strong>
            </span>
            <button
              type="button"
              className={styles.readOnlyCloneButton}
              onClick={handleCloneFromClaude}
              title="user 네임스페이스로 복제하면 편집 가능"
            >
              내 캔버스로 복제
            </button>
          </div>
        )}
        {libraryError ? (
          <p style={{ padding: 16, color: "var(--negative)" }}>
            라이브러리 로드 실패: {libraryError}
          </p>
        ) : (
          <ReactFlowProvider>
            <PipelineCanvas
              ref={canvasRef}
              library={library}
              nodes={nodes}
              edges={edges}
              nodeStatus={nodeStatus}
              nodeRows={nodeRows}
              nodeWarnings={editWarnings}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onAddNode={onAddNode}
              onConnect={onConnect}
              onSelectionChange={setSelectedId}
              readOnly={isReadOnly}
              running={running}
            />
          </ReactFlowProvider>
        )}
      </main>
      )}

      {toast && (
        <WorkspaceToast
          event={toast.event}
          variant={toast.variant}
          onAction={() => {
            const ref = { namespace: toast.event.namespace, name: toast.event.name };
            setToast(null);
            if (toast.variant === "reload") {
              void reloadCurrentWorkspaceSilently(ref);
            } else {
              void handleLoadWorkspace(ref);
            }
          }}
          onDismiss={() => setToast(null)}
        />
      )}

      {runToast && (
        <RunToast
          kind={runToast.kind}
          message={runToast.message}
          actionLabel={runToast.kind === "done" ? "결과 열기" : "확인하기"}
          onAction={() => {
            const target = runToast.action;
            setRunToast(null);
            selectTab(target);
          }}
          onDismiss={() => setRunToast(null)}
        />
      )}

      {canvasMounted && (
      <aside
        className={`${styles.sidebar}${
          panelLayout.sidebarCollapsed ? ` ${styles.collapsedPanel}` : ""
        }${hideCanvas}`}
      >
        {panelLayout.sidebarCollapsed ? (
          <button
            type="button"
            className={styles.expandStrip}
            onClick={toggleSidebarCollapsed}
            title="파라미터·결과 패널 펼치기"
            aria-label="파라미터·결과 패널 펼치기"
          >
            «
          </button>
        ) : (
          <>
            <div className={styles.sidebarSection}>
              <div className={`${styles.sidebarHeading} ${styles.panelHeader}`}>
                <h2 className={styles.sidebarHeadingText}>파라미터</h2>
                <button
                  type="button"
                  className={styles.collapseButton}
                  onClick={toggleSidebarCollapsed}
                  title="패널 접기"
                  aria-label="파라미터·결과 패널 접기"
                >
                  »
                </button>
              </div>
              <ParameterPanel
                library={library}
                selectedNodeId={selectedId}
                selectedData={selectedData}
                onParamChange={onParamChange}
                onDeleteNode={onDeleteNode}
                onToggleBypass={onToggleBypass}
                readOnly={isReadOnly}
                isOwner={owner}
              />
            </div>
            <div className={styles.sidebarSection}>
              <h2 className={styles.sidebarHeading}>결과</h2>
              {running && nodeProgress && nodeProgress.total > 0 ? (
                // 노드별 상세 진행 (전체 요약은 상단 헤더). 단위는 백엔드 unit
                // (종목/일 등) — 백테스트는 "일", per-ticker 루프는 "종목".
                <div className={styles.progress}>
                  <div className={styles.progressLabel}>
                    {(() => {
                      const n = nodes.find((x) => x.id === nodeProgress.node_id);
                      const name =
                        (n?.data as CanvasNodeData | undefined)?.label ??
                        nodeProgress.node_id;
                      const what = nodeProgress.label ? ` ${nodeProgress.label}` : "";
                      return `${name}:${what} ${nodeProgress.done}/${nodeProgress.total} ${nodeProgress.unit ?? "종목"}`;
                    })()}
                  </div>
                  <div className={styles.progressTrack}>
                    <div
                      className={styles.progressBar}
                      style={{
                        width: `${
                          (nodeProgress.done / nodeProgress.total) * 100
                        }%`,
                      }}
                    />
                  </div>
                </div>
              ) : null}
              {runError && (
                <div className={styles.errorBanner} role="alert">
                  <pre className={styles.errorBannerText}>{runError}</pre>
                  <button
                    type="button"
                    className={styles.errorBannerClose}
                    onClick={() => setRunError(null)}
                    title="에러 닫기"
                    aria-label="에러 닫기"
                  >
                    ✕
                  </button>
                </div>
              )}
              <ResultErrorBoundary
                resetKeys={[runResult, selectedId]}
                onError={onResultError}
              >
                <ResultPanel
                  result={runResult}
                  running={running}
                  selectedNodeId={selectedId}
                  selectedNodeSkipped={
                    selectedId !== null &&
                    nodeStatus[selectedId] === "skipped" &&
                    // 우회 노드도 skipped로 보고되지만 사유가 다르다 —
                    // "백테스트 전용 입력" 안내를 잘못 띄우지 않도록 제외.
                    selectedData?.disabled !== true
                  }
                  workspaceName={currentWorkspace?.name ?? null}
                />
              </ResultErrorBoundary>
            </div>
          </>
        )}
      </aside>
      )}

      {/* 도킹 채팅 자리 — 빈 그릇만 둔다. ChatPanel의 실제 DOM(chatHost)은
          useLayoutEffect가 tab에 따라 이 자리나 연구실 자리로 옮긴다. */}
      {chatInfraMounted && (
        <div
          ref={dockChatPlaceholderRef}
          className={`${styles.chatPanel}${chatDockVisible ? "" : ` ${styles.hiddenArea}`}`}
        />
      )}

      {/* ChatPanel은 단 하나, container가 절대 안 바뀌는 chatHost에만 렌더된다
          (리뷰 Critical) — container를 tab별로 바꾸면 React가 다른 Portal로
          보고 언마운트+재마운트한다(실측, App.lab-tab.test.tsx 마운트-횟수
          테스트). 그 노드 자체를 알맞은 자리로 옮기는 일은 위 useLayoutEffect가
          맡는다.
          **마운트 여부는 오직 `chatInfraMounted`만 본다** — tab이나 chatOpen을
          섞으면 다시 죽는다(리뷰 fix 2). `tab === "lab"`을 넣으면 캔버스에서
          chatOpen을 끈 채 연구실로 갔다가 다시 나가는 순간(tab도 lab이 아니고
          chatOpen도 false) 언마운트된다 — 탭 하나 건너뛴 자리에서 재발한 같은
          사고. `chatOpen`도 마운트를 좌우하면 오늘 탭에서도(기본값 true라)
          chatInfraMounted 이전에 소켓이 열려 버린다(Minor). "보이는가"와
          "떠 있는가"는 다른 질문 — 보이는가는 `chatDockVisible`(canvasTab &&
          chatOpen)과 `.labArea`의 hiddenArea가, 떠 있는가는 chatInfraMounted만
          답한다. */}
      {chatInfraMounted &&
        createPortal(
          <ChatPanel
            currentWorkspace={currentWorkspaceStr}
            onOpenWorkspace={handleChatOpenWorkspace}
            onWorkspaceWritten={handleWorkspaceWritten}
            onBacktestStarted={handleBacktestStarted}
            authRefreshKey={authRefreshKey}
            onOpenSettings={() => {
              setSettingsFocusAuth(true);
              setSettingsOpen(true);
            }}
          />,
          chatHost,
        )}
    </div>
  );
}
