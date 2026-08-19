/** 오늘의 상황판 — 계약(`GET /cockpit/today`)을 화면이 쓰는 형태로 옮긴다 (PRD §6).
 *
 *  ## 왜 응답을 그대로 안 쓰고 한 번 접는가
 *
 *  계약은 섹션마다 `status`/`error`를 따로 준다. 그 모양을 그대로 컴포넌트까지
 *  들고 가면 렌더가 매번 `status === "error"`를 **기억해서** 갈라야 하고,
 *  한 번 잊으면 F-5·F-12·F-13이 그대로 재발한다(못 물어본 것을 없는 것으로
 *  적는 결함). 그래서 경계에서 판별 유니온으로 접는다:
 *
 *      { state: "error", message } | { state: "ok", value }
 *
 *  `AutotradeModal`이 같은 실패를 겪고 같은 답을 냈다(`Loadable<T>`). "빈 배열은
 *  `ok` 안에만 존재한다"가 타입으로 강제되면, 실패를 "없음"으로 그리는 코드는
 *  **쓸 수 없다**.
 *
 *  ## 계약이 안 지켜지면
 *
 *  백엔드는 병렬로 만들어지는 중이다. 섹션이 통째로 빠졌거나 `items`가 배열이
 *  아니면 그것도 **"값을 모른다"**지 "없다"가 아니다 → `error`로 접는다.
 *  사유 문장에 계약 불일치라고 적어서, 화면만 보고 원인을 가릴 수 있게 한다.
 *
 *  ## KIS 호출 경계
 *
 *  - `getCockpitToday()` = 저장된 스냅샷 읽기. 화면을 열 때 한 번 부른다.
 *  - `refreshCockpit()`  = **실제 KIS 조회**. 사용자가 [지금 조회]를 누를 때만.
 *    폴링·자동 새로고침은 이 파일 어디에도 없다(무거운 작업의 자동 트리거
 *    거부 — 사용자 선호). 대신 `as_of`를 항상 화면에 띄워 "언제 값인지"를
 *    숨기지 않는다.
 */

import { notifyUnauthorized } from "./auth";

const API_BASE = "/api";

// ── 계약이 주는 값 (§6) ────────────────────────────────────────────────────

export interface AccountSummary {
  /** 예수금. */
  cash: number | null;
  /** 평가금액 합. */
  totalValue: number | null;
  /** 오늘 손익 — 전일 기준가가 없으면 `null`(모른다). */
  pnlToday: number | null;
  pnlTodayPct: number | null;
  /** **무엇과 비교한 값인가** — 연휴 뒤엔 "전일"이 나흘 전일 수 있다.
   *  이 날짜를 숨기면 위 손익은 읽을 수 없는(=거짓말하는) 숫자가 된다. */
  baselineDate: string | null;
  /** 그날의 총평가금액. */
  baselineValue: number | null;
}

export interface ExitLevels {
  stopLoss: number | null;
  takeProfit: number | null;
}

export interface PositionRow {
  ticker: string;
  name: string;
  qty: number | null;
  avgPrice: number | null;
  currentPrice: number | null;
  pnl: number | null;
  pnlPct: number | null;
  /** 손절/익절 라인 — 섹션 전체가 없으면 `null`(배선 안 됨). */
  exitLevels: ExitLevels | null;
}

/** 계약이 값을 열거하지만(§6) **문자열 그대로** 받는다 — 백엔드가 상태를 또
 *  늘렸을 때 화면이 그 값을 조용히 삼키는 것이 최악이기 때문이다.
 *  분류는 `orderStateView()` 한 곳에서만 하고, 모르는 값은 **원문을 띄운다**. */
export type OrderState = string;

export interface OrderRow {
  at: string;
  side: string;
  ticker: string;
  /** **주문(계획) 수량**. 백엔드가 체결 수량으로 덮지 않고 보존한다. */
  qty: number | null;
  /** 체결가가 있으면 체결가, 없으면 계획 기준가 — **어느 쪽인지는 이 값만
   *  봐서는 알 수 없다**. 그래서 아래 둘을 따로 받고, 화면은 둘로 판단한다. */
  price: number | null;
  /** 계획 기준가(발굴일 종가). */
  planPrice: number | null;
  /** 확인한 체결 평균가. `null` = **아직 체결을 확인하지 못했다**. */
  fillPrice: number | null;
  /** 실제 체결 수량. `null` = 미확인 (0주 체결과 **다르다**). */
  filledQty: number | null;
  /** 계획 | 전송 중 | 접수 | 접수(미체결) | 일부 체결 | 체결 | 실패 | 건너뜀 | 만료 */
  state: OrderState;
  reason: string;
  /** 발굴일(D). */
  intentDate: string | null;
  /** 집행일(D+1). 미집행이면 `null`. */
  executedDate: string | null;
}

export type AutotradeRunState =
  | "running"
  | "stopped"
  | "waiting"
  | "disconnected"
  | "unknown";

export interface AutotradeSummary {
  state: AutotradeRunState;
  /** 활성 스펙의 **이름** = 활성화 시점의 캔버스 키. `null` = 이름을 모른다
   *  (이름을 받기 전에 활성화됐거나 이름 없는 초안) — 그때는 지어내지 않고
   *  아래 노드 수로 대신 말한다. */
  activeSpec: string | null;
  /** 그 이름의 캔버스를 **언제 찍은 사본**인가 (ISO, 없으면 null).
   *  이름만 보여 주면 활성화 뒤 캔버스를 고쳤을 때 화면이 조용히 거짓말을 한다. */
  activeSpecActivatedAt: string | null;
  /** 활성 스펙의 노드 수. `null` = **미설정**(스펙이 없다). */
  activeSpecNodeCount: number | null;
  nextJob: { name: string; at: string | null } | null;
  lastProcessedTradeDay: string | null;
  stoppedReason: string | null;
}

export interface MarketGate {
  /** `null` = 판정 불가 (실패가 아니다 — 판정에 필요한 값이 없다는 뜻). */
  open: boolean | null;
  reason: string;
}

export type AlertLevel = "info" | "warn" | "error";

export interface AlertRow {
  level: AlertLevel;
  at: string;
  message: string;
}

// ── 섹션 상태 ──────────────────────────────────────────────────────────────

/** 한 섹션의 결과 — **세 가지를 뭉개지 않는다** (백엔드 read_model과 같은 표).
 *
 *  | 뜻 | 여기서 |
 *  |---|---|
 *  | 있다 / 없다 | `ok` + 빈 배열 (없음도 **아는 것**이다) |
 *  | 모른다 — 조회했는데 실패 | `error` + 사유 |
 *  | 모른다 — **아직 조회한 적 없음** | `unknown` + 안내 |
 *
 *  세 번째는 상황판이 첫 화면이라 생긴 정상 상태다: KIS를 자동으로 부르지
 *  않으므로 "앱을 켰고 아직 계좌를 안 봤다"가 있다. `ok`+0원으로 그리면 **빈
 *  계좌처럼**, `error`로 그리면 **고장난 것처럼** 보인다 — 둘 다 거짓말이다.
 *
 *  `asOf`는 **섹션마다** 다르다: 계좌·보유·시황은 저장된 스냅샷(과거),
 *  주문·자동매매·알림은 로컬에서 방금 읽은 값(지금)이다. */
export type SectionState<T> =
  | { state: "ok"; value: T; asOf: string | null }
  | { state: "error"; message: string; asOf: string | null }
  | { state: "unknown"; message: string; asOf: string | null };

/** 스냅샷이 아예 없는 상태를 화면이 한눈에 알도록 최상위에도 상태가 붙는다. */
export type CockpitTopStatus = "ok" | "never_refreshed";

export interface CockpitToday {
  /** 기준 시각 원문(ISO). 못 읽었으면 `null` — 화면은 그 사실을 적는다. */
  asOf: string | null;
  topStatus: CockpitTopStatus;
  /** `never_refreshed`일 때 사람이 읽는 안내. */
  topMessage: string | null;
  account: SectionState<AccountSummary>;
  positions: SectionState<PositionRow[]>;
  orders: SectionState<OrderRow[]>;
  autotrade: SectionState<AutotradeSummary>;
  marketGate: SectionState<MarketGate>;
  alerts: SectionState<AlertRow[]>;
}

/** 응답 자체를 못 받았을 때(네트워크·403·500). 섹션 실패와 다른 층이다. */
export class CockpitError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// ── 정규화 ─────────────────────────────────────────────────────────────────

const MISSING = "응답에 이 섹션이 없습니다 (백엔드 계약 불일치)";

function asRecord(v: unknown): Record<string, unknown> | null {
  return typeof v === "object" && v !== null && !Array.isArray(v)
    ? (v as Record<string, unknown>)
    : null;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

const NEVER_ASKED = "아직 조회한 적이 없습니다 — [지금 조회]를 누르면 읽어 옵니다.";

/** 섹션 봉투를 열어 세 상태 중 하나로 접는다. 판정은 여기 한 곳뿐이다. */
function section<T>(
  raw: unknown,
  read: (body: Record<string, unknown>, asOf: string | null) => SectionState<T>,
): SectionState<T> {
  const body = asRecord(raw);
  if (body === null) return { state: "error", message: MISSING, asOf: null };
  const asOf = typeof body.as_of === "string" && body.as_of !== "" ? body.as_of : null;
  if (body.status === "error") {
    return {
      state: "error",
      message: str(body.error, "사유가 오지 않았습니다"),
      asOf,
    };
  }
  if (body.status === "unknown") {
    return { state: "unknown", message: str(body.message, NEVER_ASKED), asOf };
  }
  if (body.status !== "ok") {
    return {
      state: "error",
      message: `모르는 status입니다: ${JSON.stringify(body.status)}`,
      asOf,
    };
  }
  return read(body, asOf);
}

/** `items` 배열을 요구하는 섹션 — 배열이 아니면 "모른다"지 "없다"가 아니다. */
function itemsSection<T>(
  raw: unknown,
  map: (item: Record<string, unknown>) => T,
): SectionState<T[]> {
  return section(raw, (body, asOf) => {
    if (!Array.isArray(body.items)) {
      return {
        state: "error",
        message: "items가 배열이 아닙니다 (백엔드 계약 불일치)",
        asOf,
      };
    }
    return {
      state: "ok",
      value: body.items.map((it) => map(asRecord(it) ?? {})),
      asOf,
    };
  });
}

const RUN_STATES: AutotradeRunState[] = [
  "running",
  "stopped",
  "waiting",
  "disconnected",
];

const ALERT_LEVELS: AlertLevel[] = ["info", "warn", "error"];

export function normalizeCockpitToday(raw: unknown): CockpitToday {
  const root = asRecord(raw) ?? {};
  return {
    asOf: typeof root.as_of === "string" && root.as_of !== "" ? root.as_of : null,
    topStatus: root.status === "never_refreshed" ? "never_refreshed" : "ok",
    topMessage: typeof root.message === "string" && root.message !== "" ? root.message : null,
    account: section<AccountSummary>(root.account, (b, asOf) => ({
      state: "ok",
      asOf,
      value: {
        cash: num(b.cash),
        totalValue: num(b.total_value),
        pnlToday: num(b.pnl_today),
        pnlTodayPct: num(b.pnl_today_pct),
        baselineDate:
          typeof b.baseline_date === "string" && b.baseline_date !== ""
            ? b.baseline_date
            : null,
        baselineValue: num(b.baseline_value),
      },
    })),
    positions: itemsSection<PositionRow>(root.positions, (p) => {
      const levels = asRecord(p.exit_levels);
      return {
        ticker: str(p.ticker, "?"),
        name: str(p.name, str(p.ticker, "?")),
        qty: num(p.qty),
        avgPrice: num(p.avg_price),
        currentPrice: num(p.current_price),
        pnl: num(p.pnl),
        pnlPct: num(p.pnl_pct),
        exitLevels:
          levels === null
            ? null
            : { stopLoss: num(levels.stop_loss), takeProfit: num(levels.take_profit) },
      };
    }),
    orders: itemsSection<OrderRow>(root.orders_today, (o) => ({
      at: str(o.at, "—"),
      side: str(o.side, "?"),
      ticker: str(o.ticker, "?"),
      qty: num(o.qty),
      price: num(o.price),
      planPrice: num(o.plan_price),
      fillPrice: num(o.fill_price),
      filledQty: num(o.filled_qty),
      // 원문 그대로 — 모르는 값을 여기서 "?"로 뭉개면 그 사실이 사라진다.
      state: str(o.state),
      reason: str(o.reason),
      intentDate:
        typeof o.intent_date === "string" && o.intent_date !== "" ? o.intent_date : null,
      executedDate:
        typeof o.executed_date === "string" && o.executed_date !== ""
          ? o.executed_date
          : null,
    })),
    autotrade: section<AutotradeSummary>(root.autotrade, (b, asOf) => {
      const job = asRecord(b.next_job);
      const runState = str(b.state) as AutotradeRunState;
      return {
        state: "ok",
        asOf,
        value: {
          state: RUN_STATES.includes(runState) ? runState : "unknown",
          activeSpec:
            typeof b.active_spec === "string" && b.active_spec !== ""
              ? b.active_spec
              : null,
          activeSpecActivatedAt:
            typeof b.active_spec_activated_at === "string" &&
            b.active_spec_activated_at !== ""
              ? b.active_spec_activated_at
              : null,
          activeSpecNodeCount: num(b.active_spec_node_count),
          nextJob:
            job === null
              ? null
              : {
                  name: str(job.name, "?"),
                  at: typeof job.at === "string" && job.at !== "" ? job.at : null,
                },
          lastProcessedTradeDay:
            typeof b.last_processed_trade_day === "string"
              ? b.last_processed_trade_day
              : null,
          stoppedReason:
            typeof b.stopped_reason === "string" && b.stopped_reason !== ""
              ? b.stopped_reason
              : null,
        },
      };
    }),
    marketGate: section<MarketGate>(root.market_gate, (b, asOf) => ({
      state: "ok",
      asOf,
      value: {
        open: typeof b.open === "boolean" ? b.open : null,
        reason: str(b.reason),
      },
    })),
    alerts: itemsSection<AlertRow>(root.alerts, (a) => {
      const level = str(a.level) as AlertLevel;
      return {
        level: ALERT_LEVELS.includes(level) ? level : "info",
        at: str(a.at),
        message: str(a.message, "(내용 없음)"),
      };
    }),
  };
}

// ── 호출 ───────────────────────────────────────────────────────────────────

async function readCockpitError(res: Response): Promise<CockpitError> {
  if (res.status === 401) notifyUnauthorized();
  let detail = `HTTP ${res.status}`;
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail !== "") detail = body.detail;
  } catch {
    /* 본문이 JSON이 아니면 상태코드만으로 충분하다 */
  }
  return new CockpitError(res.status, detail);
}

/** 저장된 스냅샷을 읽는다 — KIS를 부르지 않는다. */
export async function getCockpitToday(): Promise<CockpitToday> {
  const res = await fetch(`${API_BASE}/cockpit/today`);
  if (!res.ok) throw await readCockpitError(res);
  return normalizeCockpitToday(await res.json());
}

/** ⚠️ **실제 KIS 조회**. 사용자가 [지금 조회]를 누른 순간에만 부른다.
 *  응답은 갱신된 스냅샷 자체라 별도 재조회가 필요 없다. */
export async function refreshCockpit(): Promise<CockpitToday> {
  const res = await fetch(`${API_BASE}/cockpit/refresh`, { method: "POST" });
  if (!res.ok) throw await readCockpitError(res);
  return normalizeCockpitToday(await res.json());
}

// ── 표시 형식 ──────────────────────────────────────────────────────────────

const WON = new Intl.NumberFormat("ko-KR");

/** 모르는 값은 `0`이 아니라 `—`다 — 0원과 "못 읽음"은 다른 사실이다. */
export function formatWon(v: number | null): string {
  return v === null ? "—" : `${WON.format(Math.round(v))}원`;
}

export function formatQty(v: number | null): string {
  return v === null ? "—" : `${WON.format(v)}주`;
}

export function formatSignedWon(v: number | null): string {
  if (v === null) return "—";
  const sign = v > 0 ? "+" : v < 0 ? "-" : "";
  return `${sign}${WON.format(Math.abs(Math.round(v)))}원`;
}

/** 계약의 비율은 소수(0.0045 = 0.45%)다. */
export function formatSignedPct(v: number | null): string {
  if (v === null) return "—";
  const pct = v * 100;
  const sign = pct > 0 ? "+" : pct < 0 ? "-" : "";
  return `${sign}${Math.abs(pct).toFixed(2)}%`;
}

export type PnlTone = "up" | "down" | "flat" | "unknown";

/** 한국 관행: 오르면 빨강(`--up`), 내리면 파랑(`--down`). */
export function pnlTone(v: number | null): PnlTone {
  if (v === null) return "unknown";
  if (v > 0) return "up";
  if (v < 0) return "down";
  return "flat";
}

/** 현재가 대비 라인까지의 거리 — 계약이 주는 값만으로 계산한다. */
export function levelGapPct(level: number | null, current: number | null): number | null {
  if (level === null || current === null || current === 0) return null;
  return (level - current) / current;
}

/** 기준 시각 — "언제 값인지"를 숨기지 않는 자리라 실패도 원문을 남긴다. */
export function formatAsOf(iso: string | null): string {
  if (iso === null) return "기준 시각 알 수 없음";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}`
  );
}

/** 섹션 기준 시각(짧은 형식). 섹션마다 시점이 다르다 — 계좌·보유·시황은
 *  저장된 스냅샷, 주문·자동매매·알림은 방금 읽은 로컬 값이다. */
export function formatClock(iso: string | null): string | null {
  if (iso === null) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 스냅샷이 얼마나 묵었는가 — 자동 새로고침이 없으므로 이 문장이 대신한다. */
export function staleness(
  iso: string | null,
  now: Date,
): { minutes: number; text: string } | null {
  if (iso === null) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const minutes = Math.floor((now.getTime() - d.getTime()) / 60000);
  if (minutes < 0) return { minutes, text: "방금" };
  if (minutes < 1) return { minutes, text: "방금" };
  if (minutes < 60) return { minutes, text: `${minutes}분 전` };
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return { minutes, text: `${hours}시간 전` };
  return { minutes, text: `${Math.floor(hours / 24)}일 전` };
}

const RUN_STATE_TEXT: Record<AutotradeRunState, string> = {
  running: "가동 중",
  stopped: "중지",
  waiting: "대기",
  disconnected: "연결 끊김",
  unknown: "알 수 없는 상태",
};

export function runStateText(state: AutotradeRunState): string {
  return RUN_STATE_TEXT[state];
}

// ── 주문 한 줄을 읽는 법 ───────────────────────────────────────────────────
//
// 이 화면에서 사용자가 실제로 묻는 질문은 하나다: **"샀나 안 샀나."**
// 계약(§6)이 그 답을 세 조각으로 나눠 보낸다 — `state` · (`fill_price` vs
// `plan_price`) · (`filled_qty` vs `qty`). 셋을 컴포넌트가 그때그때 조립하면
// 한 곳만 잊어도 "계획가가 체결가처럼" 보인다. 그래서 판정은 전부 여기서
// 한 번만 하고, 컴포넌트는 결과를 그리기만 한다.

/** 주문 상태의 **분류**. 라벨(한국어 원문)과 층이 다르다 — 라벨은 백엔드가
 *  소유하고, 분류는 화면이 색·모양을 고르는 데만 쓴다. */
export type OrderStateKind =
  | "planned"
  | "sending"
  | "accepted"
  | "unfilled"
  | "partial"
  | "filled"
  | "failed"
  | "skipped"
  /** 화면이 **모르는 값**. 삼키지 않고 원문을 띄운다. */
  | "unrecognized";

/** "샀나?"의 답. `unknown` = 아직 물어보지 않아 **모른다**(안 샀다가 아니다). */
export type OrderBought = "yes" | "partly" | "no" | "unknown";

export interface OrderStateView {
  kind: OrderStateKind;
  /** 화면에 찍을 글자 — **언제나 백엔드 원문**이다(모르는 값이어도). */
  label: string;
  /** 한 줄 뜻풀이. 접수와 체결이 글자로도 갈리도록. */
  hint: string;
  bought: OrderBought;
}

const ORDER_STATE_KIND: Record<string, OrderStateKind> = {
  계획: "planned",
  "전송 중": "sending",
  접수: "accepted",
  "접수(미체결)": "unfilled",
  "일부 체결": "partial",
  체결: "filled",
  실패: "failed",
  건너뜀: "skipped",
  만료: "skipped",
};

const ORDER_STATE_HINT: Record<OrderStateKind, string> = {
  planned: "계획만 해 둔 주문입니다 — 아직 내지 않았습니다.",
  sending: "증권사로 보내는 중입니다 — 접수 여부를 아직 모릅니다.",
  accepted: "주문은 냈지만 체결을 아직 확인하지 않았습니다 — 샀는지 모릅니다.",
  unfilled: "확인해 보니 한 주도 체결되지 않았습니다.",
  partial: "주문 수량 중 일부만 체결됐습니다.",
  filled: "전량 체결됐습니다 — 실제로 샀습니다.",
  failed: "주문이 실패했습니다 — 체결되지 않았습니다.",
  skipped: "집행하지 않기로 한 주문입니다 — 체결되지 않았습니다.",
  unrecognized:
    "이 화면이 모르는 상태입니다 — 백엔드가 보낸 원문을 그대로 보여 줍니다 (계약 불일치일 수 있습니다).",
};

const ORDER_STATE_BOUGHT: Record<OrderStateKind, OrderBought> = {
  planned: "no",
  sending: "unknown",
  accepted: "unknown",
  unfilled: "no",
  partial: "partly",
  filled: "yes",
  failed: "no",
  skipped: "no",
  unrecognized: "unknown",
};

/** 주문 상태 한 칸.
 *
 *  **모르는 값을 삼키지 않는 이유**: 백엔드는 S1에서 `접수` 하나를 넷으로
 *  쪼갰고(§6), 또 쪼갤 수 있다. 화이트리스트에 없다고 빈 칸이나 "?"로 그리면
 *  그 다음 확장은 **화면에서 조용히 사라진다** — 라벨 매핑 누락이 몇 주 뒤
 *  "빈 칸"으로 나타나는 것이 이 저장소가 반복해 걷어낸 실패다. 그래서 원문을
 *  그대로 띄우고, 모른다는 사실을 따로 표시한다. */
export function orderStateView(state: OrderState): OrderStateView {
  const raw = state.trim();
  const kind = ORDER_STATE_KIND[raw] ?? "unrecognized";
  return {
    kind,
    label: raw !== "" ? raw : "(상태 없음)",
    hint:
      raw === ""
        ? "백엔드가 주문 상태를 보내지 않았습니다 (계약 불일치일 수 있습니다)."
        : ORDER_STATE_HINT[kind],
    bought: ORDER_STATE_BOUGHT[kind],
  };
}

export interface OrderPriceView {
  /** `fill` = 실제 체결가 · `plan` = 계획 기준가 · `none` = 둘 다 모름. */
  kind: "fill" | "plan" | "none";
  /** 주 표시 문구. 계획가는 **절대 맨 숫자로 나가지 않는다**(접두어가 붙는다). */
  label: string;
  /** 체결가와 계획가가 **다를 때만** 붙는 보조 문구. */
  sub: string | null;
  hint: string;
}

/** 가격 한 칸 — **계획가를 체결가처럼 보이게 하지 않는다.**
 *
 *  계약의 `price`는 "체결가가 있으면 체결가, 없으면 계획가"라 그 값만으로는
 *  어느 쪽인지 알 수 없다. `fill_price`가 있느냐로 갈라, 없으면 접두어
 *  (`예정`/`계획`)를 붙여 **숫자가 사실을 참칭하지 못하게** 한다. */
export function orderPriceView(row: OrderRow, kind: OrderStateKind): OrderPriceView {
  if (row.fillPrice !== null) {
    const differs = row.planPrice !== null && row.planPrice !== row.fillPrice;
    return {
      kind: "fill",
      label: formatWon(row.fillPrice),
      sub: differs ? `계획 ${formatWon(row.planPrice)}` : null,
      hint: "실제 체결 평균가입니다.",
    };
  }
  const planned = row.planPrice ?? row.price;
  if (planned === null) {
    return { kind: "none", label: "—", sub: null, hint: "가격을 알 수 없습니다." };
  }
  // 실패·건너뜀·만료는 앞으로도 체결되지 않는다 — "예정"이라고 부르면 거짓말이다.
  const dead = kind === "failed" || kind === "skipped";
  return {
    kind: "plan",
    label: `${dead ? "계획" : "예정"} ${formatWon(planned)}`,
    sub: null,
    hint: dead
      ? "체결되지 않은 주문의 계획 기준가입니다 (실제 체결가가 아닙니다)."
      : "아직 체결되지 않았습니다 — 계획 기준가입니다 (실제 체결가가 아닙니다).",
  };
}

export interface OrderQtyView {
  /** 주문(계획) 수량. */
  label: string;
  /** 체결 수량 — 미확인이면 그 사실을 적는다. */
  sub: string | null;
  /** 부분 체결 — 눈에 띄어야 하는 한 가지. */
  partial: boolean;
}

/** 수량 한 칸 — 주문 수량과 체결 수량을 **같은 숫자로 뭉개지 않는다**.
 *  백엔드가 `ordered_qty`를 체결 수량으로 덮지 않고 보존하므로 둘 다 말할 수 있다. */
export function orderQtyView(row: OrderRow, kind: OrderStateKind): OrderQtyView {
  const label = formatQty(row.qty);
  if (row.filledQty === null) {
    // 미확인은 "0주 체결"과 다른 사실이다 — 물어보지 않았을 뿐이다.
    const asking = kind === "accepted" || kind === "sending" || kind === "unrecognized";
    return { label, sub: asking ? "체결 미확인" : null, partial: false };
  }
  if (row.qty !== null && row.filledQty < row.qty) {
    return {
      label,
      sub: row.filledQty === 0 ? "체결 0주" : `${formatQty(row.filledQty)}만 체결`,
      partial: row.filledQty > 0,
    };
  }
  return { label, sub: `전량 체결 (${formatQty(row.filledQty)})`, partial: false };
}

// ── 오늘 손익의 기준선 ─────────────────────────────────────────────────────

export interface BaselineView {
  known: boolean;
  /** "무엇과 비교했는가" 한 줄. */
  text: string;
  /** 기준일이 며칠 전인가 — 못 구하면 `null`. */
  gapDays: number | null;
  /** 하루를 넘었다 = 연휴·휴장을 건너뛰었다는 뜻. 그 사실을 숨기지 않는다. */
  stale: boolean;
}

function dayGap(baselineDate: string, asOf: string | null): number | null {
  if (asOf === null) return null;
  const from = new Date(`${baselineDate}T00:00:00`);
  const to = new Date(asOf);
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return null;
  const toDay = new Date(to.getFullYear(), to.getMonth(), to.getDate());
  return Math.round((toDay.getTime() - from.getTime()) / 86400000);
}

/** 오늘 손익 옆에 붙는 "무엇과 비교한 값인가".
 *
 *  연휴 뒤에는 "전일"이 나흘 전일 수 있다 — 기준일을 숨기면 `+142,000원`이
 *  하루치 손익인 것처럼 읽히고, 그 순간 이 숫자는 거짓말이 된다. */
export function baselineView(
  account: AccountSummary,
  asOf: string | null,
): BaselineView {
  if (account.baselineDate === null) {
    return {
      known: false,
      text:
        account.pnlToday === null
          ? "비교할 전일 기준선이 아직 없습니다 (오늘이 첫 기록이면 정상입니다)."
          : "손익은 왔는데 무엇과 비교했는지가 오지 않았습니다 (백엔드 계약 불일치).",
      gapDays: null,
      stale: false,
    };
  }
  const gapDays = dayGap(account.baselineDate, asOf);
  const stale = gapDays !== null && gapDays > 1;
  const value =
    account.baselineValue === null ? "" : ` 총평가 ${formatWon(account.baselineValue)}`;
  const gap = gapDays === null ? "" : ` · ${gapDays}일 전`;
  return {
    known: true,
    text: `${account.baselineDate}${value} 대비${gap}`,
    gapDays,
    stale,
  };
}
