import type {
  ApiError,
  AutotradeStatus,
  KisItemsEnvelope,
  NodeMeta,
  PaperBalanceItem,
  PipelineRunEvent,
  PipelineSpec,
  RecentFill,
  RecentOrder,
} from "./types";
import { notifyUnauthorized } from "./auth";

const API_BASE = "/api";
const WS_BASE = "/ws";

export class ApiCallError extends Error {
  readonly status: number;
  readonly payload: ApiError;

  constructor(status: number, payload: ApiError) {
    super(payload.detail || `HTTP ${status}`);
    this.status = status;
    this.payload = payload;
  }
}

export async function getNodes(): Promise<NodeMeta[]> {
  const res = await fetch(`${API_BASE}/nodes`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

/** 자동매매 알림 채널의 **현재 실상** — 소유자 응답에만 실린다 (이슈 D).
 *
 *  `chat_id`(설정)와 `env_chat_id`(폴백)를 따로 주는 이유는 둘이 다를 때
 *  "왜 저기로 가지?"가 화면만 보고 풀려야 하기 때문이다. `source`가 승자다.
 *  봇 **토큰**은 값이 아니라 존재 여부(`bot_token_set`)만 온다.
 */
export interface AutotradeNotifyState {
  /** 설정에 저장된 값. "" = 미설정. 비밀이 아니라 마스킹하지 않는다. */
  chat_id: string;
  /** TELEGRAM_NOTIFY_CHAT_ID 폴백 값. "" = 미설정. */
  env_chat_id: string;
  /** 지금 실제로 알림이 날아갈 대상. "" = **알림 꺼짐**. */
  effective_chat_id: string;
  source: "setting" | "env" | null;
  bot_token_set: boolean;
  env_var: string;
}

/** [테스트 전송] 결과 — 성공/실패 + 사람이 읽는 사유. */
export interface NotifyTestResult {
  ok: boolean;
  reason: string;
  detail: string;
  chat_id: string;
}

/** 동시 in-flight KIS 요청 캡 (ADR 0004 "추가"). */
export interface AppSettings {
  max_inflight: number;
  /** AI 조수 모델 ID — 변경은 다음 턴부터 반영. */
  chat_model?: string;
  /** AI 턴 타임아웃(초) — 변경은 다음 턴부터 반영. */
  chat_turn_timeout_sec?: number;
  /** 공유 자원 정책(max_inflight)을 이 사용자가 바꿀 수 있는가 = 소유자인가.
   *  (이슈 14 C항 — 서버가 403으로 막지만, UI는 먼저 잠가서 알려 준다) */
  max_inflight_editable?: boolean;
  /** 거래 평면이라 **멤버에게는 null** — 화면에 섹션 자체가 그려지지 않는다. */
  autotrade_notify?: AutotradeNotifyState | null;
}

// ── 런타임 API 키 (설정 모달 표, owner 전용) — 동적 노드의 키 등록 ──────────

export interface EnvKeyEntry {
  /** 실제로 쓰이는 값의 출처 — 스토어(설정에서 저장)가 .env보다 우선한다.
   *  .env 키를 숨기면 "키가 없다"로 읽혀 유효한 키를 덮는 사고가 난다. */
  source: "store" | "dotenv";
  /** 스토어 값이 같은 이름의 .env 값을 덮는 중 — 삭제하면 .env 값 복원. */
  overrides_dotenv: boolean;
  name: string;
  /** 마스킹 미리보기 — 값 전문은 서버가 내려주지 않는다(수정=덮어쓰기). */
  preview: string;
}

export async function listEnvKeys(): Promise<EnvKeyEntry[]> {
  const res = await fetch(`${API_BASE}/settings/env-keys`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function putEnvKey(name: string, value: string): Promise<EnvKeyEntry[]> {
  const res = await fetch(`${API_BASE}/settings/env-keys`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ name, value }),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function deleteEnvKey(name: string): Promise<EnvKeyEntry[]> {
  const res = await fetch(`${API_BASE}/settings/env-keys/${name}`, {
    method: "DELETE",
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getSettings(): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/settings`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function putSettings(patch: {
  max_inflight?: number;
  chat_model?: string;
  chat_turn_timeout_sec?: number;
  /** "" = 알림 끄기(정상 값) — chat_model과 달리 빈 문자열을 걸러내면 안 된다. */
  autotrade_notify_chat_id?: string;
}): Promise<AppSettings> {
  const body: Record<string, unknown> = {};
  if (patch.max_inflight !== undefined) body.max_inflight = patch.max_inflight;
  if (patch.chat_model !== undefined && patch.chat_model !== "")
    body.chat_model = patch.chat_model;
  if (patch.chat_turn_timeout_sec !== undefined)
    body.chat_turn_timeout_sec = patch.chat_turn_timeout_sec;
  if (patch.autotrade_notify_chat_id !== undefined)
    body.autotrade_notify_chat_id = patch.autotrade_notify_chat_id;
  const res = await fetch(`${API_BASE}/settings`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

/** 자동매매 알림 채널로 **실제 텔레그램 메시지 1건**을 보낸다 (이슈 D).
 *
 *  ⚠️ 진짜 전송이다 — 호출 지점은 설정 모달의 [테스트 전송] 버튼 **하나뿐**이고,
 *  자동으로(열 때·저장할 때) 부르지 않는다. 설정만 해 두고 되는지 모르면
 *  의미가 없어서 넣은 확인 수단이다.
 */
export async function testAutotradeNotify(): Promise<NotifyTestResult> {
  const res = await fetch(`${API_BASE}/settings/autotrade-notify/test`, {
    method: "POST",
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

async function readError(res: Response): Promise<ApiCallError> {
  // 세션이 끊기면 AuthGate가 로그인 오버레이를 띄운다 (이슈 13 E항).
  // 모든 REST 호출이 이 한 곳을 지나므로 호출부마다 401을 다루지 않아도 된다.
  if (res.status === 401) notifyUnauthorized();
  let payload: ApiError = { detail: `HTTP ${res.status}` };
  try {
    payload = await res.json();
  } catch {
    /* keep default */
  }
  return new ApiCallError(res.status, payload);
}

// ── 자동매매 (S5, ADR 0005 개정 S5) ──
// 활성 스펙 활성화/해제·상태·주문(S3 원장)·체결(KIS)·잔고(KIS).

export async function getAutotradeStatus(): Promise<AutotradeStatus> {
  const res = await fetch(`${API_BASE}/autotrade/status`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getActiveSpec(): Promise<PipelineSpec | null> {
  const res = await fetch(`${API_BASE}/autotrade/active-spec`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

/** 캔버스 스펙을 단일 활성 자동매매 스펙으로 활성화(정지도 해제).
 *  Trade(mode=실테스트) 노드 없으면 백엔드 422 — detail이 throw 메시지.
 *
 *  `canvasKey`는 **라벨일 뿐이다** — 무엇이 도는지는 여기 보내는 스펙 본문이
 *  정한다(백엔드가 그 사본을 저장한다). 저장하지 않은 초안 캔버스에는 이름이
 *  없으므로 생략할 수 있고, 그때 상황판·알림은 "이름 없음"이라고 말한다. */
export async function putActiveSpec(
  spec: PipelineSpec,
  canvasKey?: string,
): Promise<AutotradeStatus> {
  const query = canvasKey
    ? `?canvas_key=${encodeURIComponent(canvasKey)}`
    : "";
  const res = await fetch(`${API_BASE}/autotrade/active-spec${query}`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function deleteActiveSpec(): Promise<AutotradeStatus> {
  const res = await fetch(`${API_BASE}/autotrade/active-spec`, {
    method: "DELETE",
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getRecentOrders(
  limit = 20,
): Promise<{ items: RecentOrder[] }> {
  const res = await fetch(
    `${API_BASE}/autotrade/recent-orders?limit=${limit}`,
  );
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getRecentFills(
  limit = 20,
): Promise<KisItemsEnvelope<RecentFill>> {
  const res = await fetch(
    `${API_BASE}/autotrade/recent-fills?limit=${limit}`,
  );
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getPaperBalance(): Promise<
  KisItemsEnvelope<PaperBalanceItem>
> {
  const res = await fetch(`${API_BASE}/autotrade/paper-balance`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export interface CacheCoverage {
  checkable: boolean;
  total: number;
  missing: number;
}

/** 실행 전 OHLCV 캐시 커버리지 점검 — 로컬 메타 검사라 빠름 (KIS 0콜). */
export async function getCacheCoverage(spec: PipelineSpec): Promise<CacheCoverage> {
  const res = await fetch(`${API_BASE}/pipeline/cache-coverage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

/** 실행 중 WebSocket 핸들 — `cancel()`로 협력적 중단 요청, `close()`로 강제 종료. */
export interface PipelineRunHandle {
  cancel(): void;
  close(): void;
}

/** WebSocket으로 PipelineSpec을 실행하면서 진행 이벤트를 콜백으로 전달.
 *  workspace: 이 실행이 속한 캔버스 키("user/foo"|"claude/bar"|"draft") —
 *  백엔드 RunHistory 바인딩(AI 패널 "이 캔버스의 결과" 조회의 근거). */
export function runPipelineStream(
  spec: PipelineSpec,
  workspace: string,
  onEvent: (event: PipelineRunEvent) => void,
): PipelineRunHandle {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${scheme}//${window.location.host}${WS_BASE}/pipeline/run`);

  ws.onopen = () => {
    ws.send(JSON.stringify({ spec, workspace }));
  };
  ws.onmessage = (e) => {
    try {
      const event = JSON.parse(e.data) as PipelineRunEvent;
      onEvent(event);
    } catch (err) {
      onEvent({
        type: "fatal",
        message: `invalid event payload: ${(err as Error).message}`,
      });
    }
  };
  ws.onerror = () => {
    onEvent({ type: "fatal", message: "WebSocket error" });
  };
  // onclose는 done/cancelled/fatal 이후 자연 종료 — 추가 이벤트 발행 없음.

  return {
    cancel: () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "cancel" }));
      }
    },
    close: () => {
      ws.close();
    },
  };
}

// ── 실행 이력 (이력 = 사용자 1급 객체, .scratch/streamsets-ux/issues/03) ──────

/** GET /run-history 목록 항목 — 가벼운 요약만. */
export interface RunHistoryItem {
  run_id: string;
  at: string;
  workspace: string | null;
  /** 실행을 요청한 대화의 캔버스 키 — workspace와 다르면 AI 대리 실행(ai/*)이
   *  원 캔버스 목록에 편입된 항목이다 (이슈 ai-panel-backlog/09). */
  origin: string | null;
  reference_time: string | null;
  /** 백테스트 구간 — 스펙 스냅샷에서 읽는다. 라이브 런·구간 없는 런은 null.
   *  (.scratch/product-benchmark/issues/06 C — 기간이 다른 런의 구분점) */
  start_date: string | null;
  end_date: string | null;
  /** 이 캔버스에서 몇 번째 백테스트인가 (구 기록은 목록 위치로 폴백). */
  experiment_index: number;
  /** 직전 런과 같은 구간을 연속 몇 회째 돌렸나. 0=미상, 1=처음. */
  in_sample_repeat: number;
  /** metrics v2 요약. metrics_version이 없으면 구버전(v1) 런 — 섞어 비교 금지. */
  summary: {
    total_return: number | null;
    cagr: number | null;
    excess_cagr: number | null;
    max_drawdown: number | null;
    sharpe_ratio: number | null;
    win_rate: number | null;
    trade_count: number | null;
    metrics_version: number | null;
  };
}

/** GET /run-history/{run_id} 상세 — 거래 전량·curve·스펙 스냅샷 포함. */
export interface RunRecordDetail {
  run_id: string;
  at: string;
  workspace: string | null;
  /** 목록 항목과 같은 의미 — AI 대리 실행이면 요청한 대화의 캔버스 키. */
  origin: string | null;
  reference_time: string | null;
  node_row_counts: Record<string, number>;
  trade_summaries: Array<Record<string, unknown>>;
  /** `disabled`는 우회(이슈 07) 스냅샷 — 옛 기록엔 키 자체가 없다(=활성).
   *  스펙 diff가 "활성 → 우회"를 읽는 근거 (이슈 08 B-5). */
  spec_nodes: Array<{
    id: string;
    type: string;
    params: Record<string, unknown>;
    disabled?: boolean;
  }>;
  /** 플로우 시각화 + 스펙 diff(target_port로 역할 재배선을 가른다, spec-diff.ts)용. */
  spec_edges: Array<{
    source: string;
    target: string;
    target_port?: string | null;
  }>;
}

export async function listRunHistory(
  workspace: string,
): Promise<RunHistoryItem[]> {
  const res = await fetch(
    `${API_BASE}/run-history?workspace=${encodeURIComponent(workspace)}`,
  );
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function getRunRecord(runId: string): Promise<RunRecordDetail> {
  const res = await fetch(
    `${API_BASE}/run-history/${encodeURIComponent(runId)}`,
  );
  if (!res.ok) throw await readError(res);
  return res.json();
}

// ── 배경 실행 중인 백테스트 (Task C1/C2) ──────────────────────────────────
//
// run_backtest가 턴 밖 데몬 스레드로 옮겨가면서(4년 스펙 헤드리스 실측
// 23분+, 턴 타임아웃 600초로는 못 버틴다) 채팅 ⏹는 더 이상 도는 계산에
// 안 닿는다 — GET /runs/active가 진행·완료를 보여주는 유일한 창이고,
// POST /runs/active/cancel이 취소의 유일한 경로다.

export interface ActiveRunProgress {
  tool: string;
  workspace: string | null;
  node_id: string | null;
  /** 화면에 바로 찍을 한글 라벨. */
  phase: string;
  /** 분기용 안정 키(node_progress|started|finished|error) — phase 한글 비교로 로직을 짜지 않는다. */
  phase_code: string;
  done: number | null;
  total: number | null;
  elapsed_sec: number;
}

export interface ActiveRunResult {
  run_id: string;
  experiment_index: number;
  /** 같은 스펙+구간 반복 횟수. 2 이상이면 과최적화 경고 대상. */
  in_sample_repeat: number;
}

/** GET /runs/active 응답 — 항상 200, 고정 키셋(한 번도 안 돌았으면 전부
 *  null). `job_id`는 이 배경 작업 자체의 식별자다 — run_history의 진짜
 *  `run_id`가 아니다(그건 완료 후 `result.run_id`에만 있다 — 혼동하면
 *  `/run-history/{id}`가 404 난다). */
export interface ActiveRunSnapshot {
  job_id: string | null;
  workspace: string | null;
  status: "running" | "done" | "error" | "cancelled" | null;
  started_at: number | null;
  finished_at: number | null;
  progress: ActiveRunProgress | null;
  error: string | null;
  result: ActiveRunResult | null;
  /** 종료 스냅샷을 사용자가 ✕로 확인했는가 — true면 UI가 바를 접는다.
   *  옵셔널: 서버는 항상 싣지만(_EMPTY 포함) 테스트 픽스처 호환용. */
  acknowledged?: boolean | null;
}

export async function getActiveRun(): Promise<ActiveRunSnapshot> {
  const res = await fetch(`${API_BASE}/runs/active`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

/** 실행 중인 백테스트를 즉시 중단. 취소할 대상이 없으면(이미 끝남 등) 404 —
 *  restoreSnapshot(chat.ts)과 같은 관례로 예외 대신 false를 돌려준다. */
export async function cancelActiveRun(): Promise<boolean> {
  const res = await fetch(`${API_BASE}/runs/active/cancel`, {
    method: "POST",
  });
  if (res.status === 404) return false;
  if (!res.ok) throw await readError(res);
  return true;
}

/** 종료된 런의 상태 바 닫기(✕) — 서버 acknowledge. 슬롯은 남아 AI의
 *  read_run_status는 계속 사실을 본다. 확인할 종료 상태가 없으면(실행
 *  중·돈 적 없음·새 런과 경합) 404 → false — cancelActiveRun과 동형 관례. */
export async function dismissActiveRun(): Promise<boolean> {
  const res = await fetch(`${API_BASE}/runs/active/dismiss`, {
    method: "POST",
  });
  if (res.status === 404) return false;
  if (!res.ok) throw await readError(res);
  return true;
}
