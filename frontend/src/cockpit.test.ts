/** 상황판 정규화 — **"실패"와 "없음"을 타입에서 가른다** (PRD §6, 감사 F-5·F-12·F-13).
 *
 *  여기서 못 박는 것은 하나다: `ok`가 아닌 것은 절대로 빈 목록이 되지 않는다.
 *  섹션이 `status="error"`든, 응답에서 통째로 빠졌든, `items`가 배열이 아니든
 *  전부 `error`로 접힌다 — 화면은 그것을 "보유 없음"으로 그릴 수단이 없다.
 */

import { describe, expect, it } from "vitest";

import {
  baselineView,
  formatAsOf,
  formatSignedPct,
  formatSignedWon,
  formatWon,
  levelGapPct,
  normalizeCockpitToday,
  orderPriceView,
  orderQtyView,
  orderStateView,
  pnlTone,
  runStateText,
  staleness,
  type AccountSummary,
  type OrderRow,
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
    active_spec_activated_at: "2026-08-19T07:05:00+00:00",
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
      // 이 CONTRACT는 S1 이전 응답이라 기준선이 없다 — 없는 값은 null이다.
      baselineDate: null,
      baselineValue: null,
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
      activeSpecActivatedAt: "2026-08-19T07:05:00+00:00",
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

  it("이름이 있어도 사본 시각이 없으면 지어내지 않는다", () => {
    // 이름만으로는 "지금 캔버스"와 "도는 사본"을 가릴 수 없다 — 시각을
    // 모르면 null이지 아무 시각이나 채우는 자리가 아니다.
    const t = normalizeCockpitToday({
      ...CONTRACT,
      autotrade: {
        status: "ok",
        state: "running",
        active_spec: "user/jeonhwang-v1",
        active_spec_activated_at: null,
        active_spec_node_count: 7,
      },
    });
    if (t.autotrade.state !== "ok") throw new Error("ok여야 한다");
    expect(t.autotrade.value.activeSpec).toBe("user/jeonhwang-v1");
    expect(t.autotrade.value.activeSpecActivatedAt).toBeNull();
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

/** 백엔드가 S1에서 계약을 넓혔다: 주문 상태가 넷으로 쪼개졌고(`접수` /
 *  `접수(미체결)` / `일부 체결` / `체결`) 체결가·체결수량이 계획가·주문수량과
 *  **따로** 실린다. 화면이 이 확장을 모르면 "냈다"와 "샀다"가 다시 같은 말이
 *  된다 — 이 계약이 없애려던 바로 그 뭉개기다. */
describe("주문 상태 — 접수와 체결은 다른 말이다", () => {
  it("계약이 열거한 아홉 값을 전부 분류한다", () => {
    const kinds = [
      ["계획", "planned"],
      ["전송 중", "sending"],
      ["접수", "accepted"],
      ["접수(미체결)", "unfilled"],
      ["일부 체결", "partial"],
      ["체결", "filled"],
      ["실패", "failed"],
      ["건너뜀", "skipped"],
      ["만료", "skipped"],
    ] as const;
    for (const [label, kind] of kinds) {
      expect(orderStateView(label).kind).toBe(kind);
      expect(orderStateView(label).label).toBe(label);
    }
  });

  it("'접수'는 샀는지 모른다, '체결'만 샀다", () => {
    expect(orderStateView("접수").bought).toBe("unknown");
    expect(orderStateView("체결").bought).toBe("yes");
    expect(orderStateView("일부 체결").bought).toBe("partly");
    expect(orderStateView("접수(미체결)").bought).toBe("no");
    expect(orderStateView("실패").bought).toBe("no");
  });

  it("모르는 값은 삼키지 않고 **원문을 그대로** 들고 간다", () => {
    const v = orderStateView("취소 요청 중");
    expect(v.kind).toBe("unrecognized");
    expect(v.label).toBe("취소 요청 중"); // 빈 칸도 "?"도 아니다
    expect(v.hint).toContain("모르는 상태");
    expect(v.bought).toBe("unknown"); // 모르는 값을 "안 샀다"로 읽지 않는다
  });

  it("상태가 아예 안 와도 빈 칸이 되지 않는다", () => {
    const v = orderStateView("");
    expect(v.kind).toBe("unrecognized");
    expect(v.label).toBe("(상태 없음)");
    expect(v.hint).toContain("계약 불일치");
  });

  it("정규화가 state 원문을 보존한다 (모르는 값을 '?'로 덮지 않는다)", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      orders_today: {
        status: "ok",
        items: [{ ...CONTRACT.orders_today.items[0], state: "취소 요청 중" }],
      },
    });
    if (t.orders.state !== "ok") throw new Error("ok여야 한다");
    expect(t.orders.value[0].state).toBe("취소 요청 중");
  });
});

const ORDER: OrderRow = {
  at: "09:05",
  side: "매수",
  ticker: "005930",
  qty: 3,
  price: 71000,
  planPrice: 71000,
  fillPrice: null,
  filledQty: null,
  state: "접수",
  reason: "",
  intentDate: "2026-08-18",
  executedDate: "2026-08-19",
};

describe("가격 — 계획가가 체결가처럼 보이지 않는다", () => {
  it("체결가가 있으면 맨 숫자로, 계획가가 다르면 같이 적는다", () => {
    const v = orderPriceView({ ...ORDER, fillPrice: 71500, price: 71500 }, "filled");
    expect(v.kind).toBe("fill");
    expect(v.label).toBe("71,500원");
    expect(v.sub).toBe("계획 71,000원");
  });

  it("체결가와 계획가가 같으면 군더더기를 붙이지 않는다", () => {
    const v = orderPriceView({ ...ORDER, fillPrice: 71000, price: 71000 }, "filled");
    expect(v.sub).toBeNull();
  });

  it("체결 전 가격은 '예정' 접두어를 달고 나간다", () => {
    const v = orderPriceView(ORDER, "accepted");
    expect(v.kind).toBe("plan");
    expect(v.label).toBe("예정 71,000원");
    expect(v.label).not.toBe("71,000원"); // 맨 숫자면 체결가처럼 보인다
    expect(v.hint).toContain("실제 체결가가 아닙니다");
  });

  it("실패·건너뜀은 앞으로도 안 붙는다 — '예정'이 아니라 '계획'", () => {
    expect(orderPriceView({ ...ORDER, state: "실패" }, "failed").label).toBe(
      "계획 71,000원",
    );
    expect(orderPriceView({ ...ORDER, state: "건너뜀" }, "skipped").label).toBe(
      "계획 71,000원",
    );
  });

  it("둘 다 없으면 —", () => {
    const v = orderPriceView({ ...ORDER, price: null, planPrice: null }, "accepted");
    expect(v.kind).toBe("none");
    expect(v.label).toBe("—");
  });

  it("정규화가 체결가·계획가·체결수량을 각각 옮긴다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      orders_today: {
        status: "ok",
        items: [
          {
            at: "09:05",
            side: "매수",
            ticker: "005930",
            qty: 3,
            price: 71500,
            plan_price: 71000,
            fill_price: 71500,
            filled_qty: 2,
            state: "일부 체결",
            reason: "발굴 선정",
            intent_date: "2026-08-18",
            executed_date: "2026-08-19",
          },
        ],
      },
    });
    if (t.orders.state !== "ok") throw new Error("ok여야 한다");
    expect(t.orders.value[0]).toEqual({
      at: "09:05",
      side: "매수",
      ticker: "005930",
      qty: 3,
      price: 71500,
      planPrice: 71000,
      fillPrice: 71500,
      filledQty: 2,
      state: "일부 체결",
      reason: "발굴 선정",
      intentDate: "2026-08-18",
      executedDate: "2026-08-19",
    });
  });

  it("옛 계약(새 필드 없음)도 읽는다 — 없는 값은 null이지 0이 아니다", () => {
    const t = normalizeCockpitToday(CONTRACT);
    if (t.orders.state !== "ok") throw new Error("ok여야 한다");
    expect(t.orders.value[0].fillPrice).toBeNull();
    expect(t.orders.value[0].filledQty).toBeNull();
  });
});

describe("수량 — 주문 수량과 체결 수량을 뭉개지 않는다", () => {
  it("부분 체결이 보인다", () => {
    const v = orderQtyView({ ...ORDER, filledQty: 1 }, "partial");
    expect(v.label).toBe("3주");
    expect(v.sub).toBe("1주만 체결");
    expect(v.partial).toBe(true);
  });

  it("미확인(null)과 0주 체결은 다른 사실이다", () => {
    expect(orderQtyView({ ...ORDER, filledQty: null }, "accepted").sub).toBe(
      "체결 미확인",
    );
    expect(orderQtyView({ ...ORDER, filledQty: 0 }, "unfilled").sub).toBe("체결 0주");
    expect(orderQtyView({ ...ORDER, filledQty: 0 }, "unfilled").partial).toBe(false);
  });

  it("전량 체결은 그렇게 말한다", () => {
    const v = orderQtyView({ ...ORDER, filledQty: 3 }, "filled");
    expect(v.sub).toBe("전량 체결 (3주)");
    expect(v.partial).toBe(false);
  });

  it("계획·건너뜀은 체결 이야기를 꺼내지 않는다", () => {
    expect(orderQtyView({ ...ORDER, filledQty: null }, "planned").sub).toBeNull();
    expect(orderQtyView({ ...ORDER, filledQty: null }, "skipped").sub).toBeNull();
  });
});

/** `account.baseline_date`·`baseline_value` — 백엔드는 보내고 있는데 화면이
 *  안 쓰면, 연휴 뒤 나흘치 손익이 하루치인 것처럼 읽힌다. */
describe("오늘 손익 — 무엇과 비교했는지를 함께 말한다", () => {
  const ACCOUNT: AccountSummary = {
    cash: 9500000,
    totalValue: 10120000,
    pnlToday: 120000,
    pnlTodayPct: 0.012,
    baselineDate: "2026-08-18",
    baselineValue: 10000000,
  };

  it("기준일과 그때의 총평가금액을 적는다", () => {
    const v = baselineView(ACCOUNT, "2026-08-19T16:05:00+09:00");
    expect(v.known).toBe(true);
    expect(v.text).toContain("2026-08-18");
    expect(v.text).toContain("10,000,000원");
    expect(v.gapDays).toBe(1);
    expect(v.stale).toBe(false);
  });

  it("연휴 뒤 — 기준선이 나흘 전이면 그 사실이 드러난다", () => {
    const v = baselineView(
      { ...ACCOUNT, baselineDate: "2026-08-15" },
      "2026-08-19T16:05:00+09:00",
    );
    expect(v.gapDays).toBe(4);
    expect(v.stale).toBe(true);
    expect(v.text).toContain("4일 전");
  });

  it("기준일이 없고 손익도 없으면 정상 안내다 (실패가 아니다)", () => {
    const v = baselineView(
      {
        ...ACCOUNT,
        baselineDate: null,
        baselineValue: null,
        pnlToday: null,
        pnlTodayPct: null,
      },
      "2026-08-19T16:05:00+09:00",
    );
    expect(v.known).toBe(false);
    expect(v.text).toContain("첫 기록");
  });

  it("손익은 왔는데 기준일이 없으면 계약 불일치라고 말한다", () => {
    const v = baselineView(
      { ...ACCOUNT, baselineDate: null, baselineValue: null },
      "2026-08-19T16:05:00+09:00",
    );
    expect(v.known).toBe(false);
    expect(v.text).toContain("계약 불일치");
  });

  it("정규화가 baseline_date·baseline_value를 옮긴다", () => {
    const t = normalizeCockpitToday({
      ...CONTRACT,
      account: {
        ...CONTRACT.account,
        baseline_date: "2026-08-18",
        baseline_value: 10000000,
      },
    });
    if (t.account.state !== "ok") throw new Error("ok여야 한다");
    expect(t.account.value.baselineDate).toBe("2026-08-18");
    expect(t.account.value.baselineValue).toBe(10000000);
  });

  it("옛 계약(기준선 없음)에서는 null이다", () => {
    const t = normalizeCockpitToday(CONTRACT);
    if (t.account.state !== "ok") throw new Error("ok여야 한다");
    expect(t.account.value.baselineDate).toBeNull();
    expect(t.account.value.baselineValue).toBeNull();
  });
});
