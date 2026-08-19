/** 상황판 정규화 — **"실패"와 "없음"을 타입에서 가른다** (PRD §6, 감사 F-5·F-12·F-13).
 *
 *  여기서 못 박는 것은 하나다: `ok`가 아닌 것은 절대로 빈 목록이 되지 않는다.
 *  섹션이 `status="error"`든, 응답에서 통째로 빠졌든, `items`가 배열이 아니든
 *  전부 `error`로 접힌다 — 화면은 그것을 "보유 없음"으로 그릴 수단이 없다.
 */

import { describe, expect, it } from "vitest";

import {
  formatAsOf,
  formatSignedPct,
  formatSignedWon,
  formatWon,
  levelGapPct,
  normalizeCockpitToday,
  pnlTone,
  runStateText,
  staleness,
} from "./cockpit";

/** PRD §6의 예시 응답 그대로. */
const CONTRACT = {
  as_of: "2026-08-19T16:05:00+09:00",
  account: {
    status: "ok",
    cash: 9500000,
    total_value: 10120000,
    pnl_today: 45000,
    pnl_today_pct: 0.0045,
    error: null,
  },
  positions: {
    status: "ok",
    items: [
      {
        ticker: "005930",
        name: "삼성전자",
        qty: 3,
        avg_price: 71000,
        current_price: 72500,
        pnl: 4500,
        pnl_pct: 0.021,
        exit_levels: { stop_loss: 67450, take_profit: 74550 },
      },
    ],
    error: null,
  },
  orders_today: {
    status: "ok",
    items: [
      {
        at: "09:05",
        side: "매수",
        ticker: "005930",
        qty: 3,
        price: 71000,
        state: "체결",
        reason: "발굴: 전황 6층 v1",
      },
    ],
    error: null,
  },
  autotrade: {
    status: "ok",
    state: "running",
    active_spec: "user/jeonhwang-v1",
    next_job: { name: "발굴", at: "2026-08-19T15:40:00+09:00" },
    error: null,
  },
  market_gate: {
    status: "ok",
    open: true,
    reason: "코스피가 20일선 위",
    error: null,
  },
  alerts: {
    status: "ok",
    items: [{ level: "warn", at: "2026-08-19T09:05:00+09:00", message: "주문 실패" }],
    error: null,
  },
};

describe("normalizeCockpitToday — 계약 그대로", () => {
  it("여섯 섹션을 모두 ok로 읽는다", () => {
    const t = normalizeCockpitToday(CONTRACT);
    expect(t.asOf).toBe("2026-08-19T16:05:00+09:00");
    for (const s of [
      t.account,
      t.positions,
      t.orders,
      t.autotrade,
      t.marketGate,
      t.alerts,
    ]) {
      expect(s.state).toBe("ok");
    }
  });

  it("값을 snake_case에서 그대로 옮긴다", () => {
    const t = normalizeCockpitToday(CONTRACT);
    if (t.account.state !== "ok") throw new Error("ok여야 한다");
    expect(t.account.value).toEqual({
      cash: 9500000,
      totalValue: 10120000,
      pnlToday: 45000,
      pnlTodayPct: 0.0045,
    });

    if (t.positions.state !== "ok") throw new Error("ok여야 한다");
    expect(t.positions.value[0].name).toBe("삼성전자");
    expect(t.positions.value[0].exitLevels).toEqual({
      stopLoss: 67450,
      takeProfit: 74550,
    });

    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value).toEqual({
      state: "running",
      activeSpec: "user/jeonhwang-v1",
      activeSpecNodeCount: null,
      nextJob: { name: "발굴", at: "2026-08-19T15:40:00+09:00" },
      lastProcessedTradeDay: null,
      stoppedReason: null,
    });
  });
});

describe("실패는 절대 '없음'이 되지 않는다", () => {
  it("status=error면 사유를 그대로 들고 error가 된다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      positions: { status: "error", items: [], error: "KIS 레이트 리밋" },
    });
    expect(t.positions).toEqual({
      state: "error",
      message: "KIS 레이트 리밋",
      asOf: null,
    });
  });

  it("status=error인데 사유가 비어 있어도 '없음'으로 새지 않는다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      positions: { status: "error", items: [], error: null },
    });
    expect(t.positions.state).toBe("error");
  });

  it("섹션이 통째로 빠지면 계약 불일치로 error가 된다", () => {
    const raw = { ...CONTRACT } as Record<string, unknown>;
    delete raw.orders_today;
    const t = normalizeCockpitToday(raw);
    expect(t.orders.state).toBe("error");
    if (t.orders.state !== "error") throw new Error("error여야 한다");
    expect(t.orders.message).toContain("계약 불일치");
  });

  it("items가 배열이 아니면 error다 (빈 목록으로 읽지 않는다)", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      alerts: { status: "ok", items: null, error: null },
    });
    expect(t.alerts.state).toBe("error");
  });

  it("응답 전체가 쓰레기여도 여섯 섹션이 전부 error로 남는다", () => {
    const t = normalizeCockpitToday("nope");
    expect(t.asOf).toBeNull();
    for (const s of [
      t.account,
      t.positions,
      t.orders,
      t.autotrade,
      t.marketGate,
      t.alerts,
    ]) {
      expect(s.state).toBe("error");
    }
  });

  it("한 섹션의 실패가 다른 섹션을 끌고 들어가지 않는다 (부분 성공)", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      account: { status: "error", error: "HTTP 502" },
      market_gate: { status: "error", error: "지수 데이터 없음" },
    });
    expect(t.account.state).toBe("error");
    expect(t.marketGate.state).toBe("error");
    expect(t.positions.state).toBe("ok");
    expect(t.orders.state).toBe("ok");
    expect(t.autotrade.state).toBe("ok");
    expect(t.alerts.state).toBe("ok");
  });
});

/** 백엔드가 계약을 확장했다(read_model.py): 세 번째 상태 `unknown` =
 *  **아직 조회한 적 없음**. 상황판이 첫 화면이라 KIS를 자동으로 부르지 않으므로
 *  "앱을 켰고 아직 계좌를 안 봤다"가 정상 상태로 존재한다. `ok`+0원이면 빈
 *  계좌처럼, `error`면 고장난 것처럼 보인다 — 둘 다 거짓말이다. */
describe("세 번째 상태 — 아직 조회한 적 없음", () => {
  const NEVER = "아직 계좌를 조회한 적이 없습니다 — [지금 조회]를 누르면…";

  it("unknown은 error도 ok도 아니다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      status: "never_refreshed",
      message: NEVER,
      account: {
        status: "unknown",
        as_of: null,
        error: null,
        message: NEVER,
        cash: null,
        total_value: null,
      },
    });
    expect(t.account).toEqual({ state: "unknown", message: NEVER, asOf: null });
    expect(t.topStatus).toBe("never_refreshed");
    expect(t.topMessage).toBe(NEVER);
  });

  it("unknown이면서 items=[]여도 '없음'으로 읽지 않는다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      positions: { status: "unknown", message: NEVER, items: [] },
    });
    expect(t.positions.state).toBe("unknown");
  });

  it("스냅샷이 있으면 최상위 status는 ok다", () => {
    expect(normalizeCockpitToday(CONTRACT).topStatus).toBe("ok");
  });
});

describe("섹션마다 기준 시각이 다르다 (스냅샷 vs 지금 값)", () => {
  it("섹션의 as_of를 그대로 싣는다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      account: { ...CONTRACT.account, as_of: "2026-08-19T15:00:00+09:00" },
      orders_today: { ...CONTRACT.orders_today, as_of: "2026-08-19T16:05:00+09:00" },
    });
    expect(t.account.asOf).toBe("2026-08-19T15:00:00+09:00");
    expect(t.orders.asOf).toBe("2026-08-19T16:05:00+09:00");
  });

  it("실패한 섹션도 언제 시도했는지를 잃지 않는다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      account: { status: "error", as_of: "2026-08-19T15:00:00+09:00", error: "타임아웃" },
    });
    expect(t.account).toEqual({
      state: "error",
      message: "타임아웃",
      asOf: "2026-08-19T15:00:00+09:00",
    });
  });
});

describe("자동매매 — 이름이 없으면 노드 수로 말한다", () => {
  it("active_spec이 null이어도 노드 수가 있으면 '미설정'이 아니다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      autotrade: {
        status: "ok",
        state: "running",
        active_spec: null,
        active_spec_node_count: 7,
        next_job: { name: "발굴", at: null },
        last_processed_trade_day: "2026-08-19",
        stopped_reason: null,
      },
    });
    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value.activeSpec).toBeNull();
    expect(t.autotrade.value.activeSpecNodeCount).toBe(7);
    expect(t.autotrade.value.nextJob).toEqual({ name: "발굴", at: null });
    expect(t.autotrade.value.lastProcessedTradeDay).toBe("2026-08-19");
  });

  it("노드 수도 없으면 진짜 미설정이다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      autotrade: { status: "ok", state: "waiting", active_spec: null },
    });
    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value.activeSpecNodeCount).toBeNull();
  });
});

describe("'없음'은 ok 안에만 있다", () => {
  it("빈 배열은 ok로 남는다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      positions: { status: "ok", items: [], error: null },
    });
    expect(t.positions).toEqual({ state: "ok", value: [], asOf: null });
  });

  it("활성 스펙 null·게이트 판정 불가는 실패가 아니다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      autotrade: { status: "ok", state: "waiting", active_spec: null, next_job: null },
      market_gate: { status: "ok", open: null, reason: "지수 미수신" },
    });
    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value.activeSpec).toBeNull();
    if (t.marketGate.state !== "ok") throw new Error("ok여야 한다");
    expect(t.marketGate.value.open).toBeNull();
  });

  it("모르는 state 문자열은 unknown으로 접되 섹션은 ok다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      autotrade: { status: "ok", state: "확장된무언가", active_spec: null },
    });
    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value.state).toBe("unknown");
    expect(runStateText("unknown")).toContain("알 수 없");
  });
});

describe("표시 형식 — 모르는 값은 0이 아니다", () => {
  it("null은 —", () => {
    expect(formatWon(null)).toBe("—");
    expect(formatSignedWon(null)).toBe("—");
    expect(formatSignedPct(null)).toBe("—");
  });

  it("금액·비율에 부호가 붙는다", () => {
    expect(formatWon(9500000)).toBe("9,500,000원");
    expect(formatSignedWon(45000)).toBe("+45,000원");
    expect(formatSignedWon(-45000)).toBe("-45,000원");
    expect(formatSignedWon(0)).toBe("0원");
    expect(formatSignedPct(0.0045)).toBe("+0.45%");
    expect(formatSignedPct(-0.021)).toBe("-2.10%");
  });

  it("한국 관행 — 오르면 up(빨강), 내리면 down(파랑)", () => {
    expect(pnlTone(1)).toBe("up");
    expect(pnlTone(-1)).toBe("down");
    expect(pnlTone(0)).toBe("flat");
    expect(pnlTone(null)).toBe("unknown");
  });

  it("라인까지의 거리는 현재가 대비 비율", () => {
    expect(levelGapPct(67450, 72500)).toBeCloseTo(-0.0697, 4);
    expect(levelGapPct(null, 72500)).toBeNull();
    expect(levelGapPct(67450, null)).toBeNull();
    expect(levelGapPct(67450, 0)).toBeNull();
  });

  it("기준 시각은 못 읽어도 감추지 않는다", () => {
    expect(formatAsOf(null)).toContain("알 수 없음");
    expect(formatAsOf("깨진값")).toBe("깨진값");
    expect(formatAsOf("2026-08-19T16:05:00+09:00")).toMatch(/^2026-08-19 \d\d:\d\d$/);
  });

  it("스냅샷이 얼마나 묵었는지 말한다 (자동 새로고침이 없으므로)", () => {
    const now = new Date("2026-08-19T17:05:00+09:00");
    expect(staleness("2026-08-19T17:05:00+09:00", now)?.text).toBe("방금");
    expect(staleness("2026-08-19T16:35:00+09:00", now)?.text).toBe("30분 전");
    expect(staleness("2026-08-19T14:05:00+09:00", now)?.text).toBe("3시간 전");
    expect(staleness("2026-08-17T17:05:00+09:00", now)?.text).toBe("2일 전");
    expect(staleness(null, now)).toBeNull();
  });
});
