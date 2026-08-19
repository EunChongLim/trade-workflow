/** 오늘의 상황판 — 화면이 지키는 두 약속 (PRD S2).
 *
 *  1. **"조회 실패"와 "없음"을 화면에서 가른다.** 감사 FAIL 14건 중 셋
 *     (F-5·F-12·F-13)이 전부 이 구분이 없어서 났다. 여기서는 세 가지를
 *     못 박는다 — 실패한 섹션은 (a) 숨지 않고 (b) "없습니다"를 말하지 않으며
 *     (c) 옆 섹션의 값을 가리지 않는다.
 *  2. **KIS는 자동으로 부르지 않는다.** 화면을 열어도, 시간이 지나도
 *     `refreshCockpit`(=`POST /cockpit/refresh`)은 0회다. 사용자가 버튼을
 *     누른 뒤에만 1회. 대신 기준 시각이 항상 화면에 있다.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const getCockpitToday = vi.fn();
const refreshCockpit = vi.fn();

vi.mock("./cockpit", async () => {
  const actual = await vi.importActual<typeof import("./cockpit")>("./cockpit");
  return {
    ...actual,
    getCockpitToday: () => getCockpitToday(),
    refreshCockpit: () => refreshCockpit(),
  };
});

const { normalizeCockpitToday } = await import("./cockpit");
const { CockpitView } = await import("./CockpitView");

const NOW = () => new Date("2026-08-19T16:35:00+09:00");

function ok(overrides: Record<string, unknown> = {}) {
  return normalizeCockpitToday({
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
    market_gate: { status: "ok", open: true, reason: "코스피가 20일선 위", error: null },
    alerts: {
      status: "ok",
      items: [{ level: "warn", at: "2026-08-19T09:05:00+09:00", message: "주문 1건 실패" }],
      error: null,
    },
    ...overrides,
  });
}

/** 섹션 제목으로 그 카드를 집는다 — 카드가 통째로 사라졌는지도 여기서 걸린다. */
function card(title: string): HTMLElement {
  const heading = screen.getByRole("heading", { name: title });
  const section = heading.closest("section");
  if (section === null) throw new Error(`${title} 섹션이 없다`);
  return section;
}

beforeEach(() => {
  vi.clearAllMocks();
  getCockpitToday.mockResolvedValue(ok());
  refreshCockpit.mockResolvedValue(ok());
});

describe("정상 — 여섯 섹션이 다 보인다", () => {
  it("계좌·보유·주문·자동매매·시황·알림", async () => {
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });

    expect(within(card("계좌")).getByText("9,500,000원")).toBeInTheDocument();
    expect(within(card("계좌")).getByText(/\+45,000원/)).toBeInTheDocument();
    expect(within(card("보유 종목")).getByText("삼성전자")).toBeInTheDocument();
    // 손절·익절 라인 — 이 화면의 존재 이유 중 하나다.
    expect(within(card("보유 종목")).getByText(/손절 67,450원/)).toBeInTheDocument();
    expect(within(card("보유 종목")).getByText(/익절 74,550원/)).toBeInTheDocument();
    expect(within(card("오늘 주문")).getByText("발굴: 전황 6층 v1")).toBeInTheDocument();
    expect(within(card("자동매매")).getByText("가동 중")).toBeInTheDocument();
    expect(
      within(card("자동매매")).getByText("user/jeonhwang-v1"),
    ).toBeInTheDocument();
    // 이름만 그리면 캔버스를 고친 뒤 화면이 조용히 거짓말을 한다 — 도는 것은
    // 활성화 시점의 사본이므로 언제 찍은 사본인지 함께 말한다.
    expect(
      within(card("자동매매")).getByText(/활성화 사본/),
    ).toBeInTheDocument();
    expect(within(card("시황 게이트")).getByText(/열림/)).toBeInTheDocument();
    expect(within(card("최근 알림")).getByText("주문 1건 실패")).toBeInTheDocument();

    // 어느 시점의 값인지 — 자동 갱신이 없으므로 이 줄이 계약이다.
    expect(screen.getByText(/기준 2026-08-19 \d\d:\d\d/)).toBeInTheDocument();
    expect(screen.getByText(/30분 전/)).toBeInTheDocument();
  });
});

describe("KIS 자동 조회 금지", () => {
  it("화면을 열어도 refresh(POST)는 0회다", async () => {
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });
    expect(getCockpitToday).toHaveBeenCalledTimes(1); // 저장된 스냅샷만
    expect(refreshCockpit).not.toHaveBeenCalled();
  });

  it("시간이 지나도 스스로 다시 부르지 않는다 (폴링 없음)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<CockpitView now={NOW} />);
      await screen.findByRole("heading", { name: "계좌" });
      await vi.advanceTimersByTimeAsync(10 * 60 * 1000);
      expect(getCockpitToday).toHaveBeenCalledTimes(1);
      expect(refreshCockpit).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("[지금 조회]를 눌러야 KIS로 나간다", async () => {
    const user = userEvent.setup();
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });

    await user.click(screen.getByRole("button", { name: "지금 조회" }));
    await waitFor(() => expect(refreshCockpit).toHaveBeenCalledTimes(1));
    expect(getCockpitToday).toHaveBeenCalledTimes(1); // 스냅샷 재조회는 별개 버튼
  });

  it("[다시 읽기]는 스냅샷만 다시 읽는다 (KIS 미호출)", async () => {
    const user = userEvent.setup();
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });

    await user.click(screen.getByRole("button", { name: "다시 읽기" }));
    await waitFor(() => expect(getCockpitToday).toHaveBeenCalledTimes(2));
    expect(refreshCockpit).not.toHaveBeenCalled();
  });

  it("KIS 조회가 실패해도 앞의 스냅샷을 지우지 않는다", async () => {
    const user = userEvent.setup();
    refreshCockpit.mockRejectedValue(new Error("HTTP 429 레이트 리밋"));
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });

    await user.click(screen.getByRole("button", { name: "지금 조회" }));
    expect(await screen.findByText(/지금 조회 실패/)).toBeInTheDocument();
    // 값이 남아 있고, 기준 시각이 그 나이를 말한다.
    expect(within(card("계좌")).getByText("9,500,000원")).toBeInTheDocument();
    expect(screen.getByText(/기준 2026-08-19/)).toBeInTheDocument();
  });
});

describe("'없음'은 '없습니다'라고만 말한다", () => {
  it("빈 목록은 실패 문구 없이 없음만", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        positions: { status: "ok", items: [], error: null },
        orders_today: { status: "ok", items: [], error: null },
        alerts: { status: "ok", items: [], error: null },
      }),
    );
    render(<CockpitView now={NOW} />);
    expect(await screen.findByText("보유 종목이 없습니다.")).toBeInTheDocument();
    expect(screen.getByText("오늘 주문이 없습니다.")).toBeInTheDocument();
    expect(screen.getByText("최근 알림이 없습니다.")).toBeInTheDocument();
    expect(screen.queryByText(/조회 실패 — 값을 알 수 없습니다/)).toBeNull();
  });

  it("활성 스펙 미설정·게이트 판정 불가는 실패가 아니다", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        autotrade: { status: "ok", state: "waiting", active_spec: null, next_job: null },
        market_gate: { status: "ok", open: null, reason: "", error: null },
      }),
    );
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "자동매매" });
    expect(within(card("자동매매")).getByText("미설정")).toBeInTheDocument();
    expect(within(card("시황 게이트")).getByText("판정 불가")).toBeInTheDocument();
    expect(
      within(card("시황 게이트")).getByText(/닫혔다는 뜻이 아닙니다/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/조회 실패 — 값을 알 수 없습니다/)).toBeNull();
  });

  it("이름을 모르는 활성 스펙은 '미설정'이 아니라 노드 수로 말한다", async () => {
    // 이름을 받기 전에 활성화된 스펙 — 마이그레이션을 강요하지 않는다.
    getCockpitToday.mockResolvedValue(
      ok({
        autotrade: {
          status: "ok",
          state: "running",
          active_spec: null,
          active_spec_activated_at: null,
          active_spec_node_count: 12,
          next_job: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "자동매매" });
    expect(
      within(card("자동매매")).getByText("노드 12개 (이름 없음)"),
    ).toBeInTheDocument();
    expect(within(card("자동매매")).queryByText("미설정")).toBeNull();
  });
});

describe("섹션 실패 — 숨지 않고, '없음'을 말하지 않고, 옆을 가리지 않는다", () => {
  beforeEach(() => {
    getCockpitToday.mockResolvedValue(
      ok({
        positions: { status: "error", items: [], error: "KIS HTTP 500" },
        account: { status: "error", error: "잔고 조회 타임아웃" },
      }),
    );
  });

  it("실패한 섹션은 제목을 남긴 채 실패를 말한다", async () => {
    render(<CockpitView now={NOW} />);
    const positions = await waitFor(() => card("보유 종목"));
    expect(
      within(positions).getByText(
        /보유 종목 조회 실패 — 값을 알 수 없습니다 \(없다는 뜻이 아닙니다\)/,
      ),
    ).toBeInTheDocument();
    expect(within(positions).getByText("KIS HTTP 500")).toBeInTheDocument();
  });

  it("실패한 섹션은 '없습니다'를 동시에 말하지 않는다 (F-12)", async () => {
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("보유 종목"));
    expect(screen.queryByText("보유 종목이 없습니다.")).toBeNull();
  });

  it("한 섹션 실패가 다른 섹션을 가리지 않는다 (부분 성공)", async () => {
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("보유 종목"));
    // 계좌·보유는 실패, 나머지 넷은 값이 그대로 보인다.
    expect(within(card("오늘 주문")).getByText("발굴: 전황 6층 v1")).toBeInTheDocument();
    expect(within(card("자동매매")).getByText("가동 중")).toBeInTheDocument();
    expect(within(card("시황 게이트")).getByText(/열림/)).toBeInTheDocument();
    expect(within(card("최근 알림")).getByText("주문 1건 실패")).toBeInTheDocument();
    expect(screen.getAllByText(/조회 실패 — 값을 알 수 없습니다/)).toHaveLength(2);
  });

  it("계약에 없는 섹션도 '없음'이 아니라 실패로 읽는다", async () => {
    const raw = ok() as unknown as Record<string, unknown>;
    getCockpitToday.mockResolvedValue({
      ...raw,
      alerts: { state: "error", message: "응답에 이 섹션이 없습니다 (백엔드 계약 불일치)" },
    });
    render(<CockpitView now={NOW} />);
    const alerts = await waitFor(() => card("최근 알림"));
    expect(within(alerts).getByText(/계약 불일치/)).toBeInTheDocument();
    expect(screen.queryByText("최근 알림이 없습니다.")).toBeNull();
  });
});

/** 백엔드 계약 확장(read_model.py): `unknown` = **아직 조회한 적 없음**.
 *  상황판이 KIS를 자동으로 부르지 않기 때문에 생기는 정상 상태다. */
describe("아직 조회한 적 없음 — 실패도 없음도 아니다", () => {
  const NEVER = "아직 계좌를 조회한 적이 없습니다 — [지금 조회]를 누르면 읽어 옵니다.";

  beforeEach(() => {
    getCockpitToday.mockResolvedValue(
      normalizeCockpitToday({
        as_of: null,
        status: "never_refreshed",
        message: NEVER,
        account: { status: "unknown", message: NEVER, cash: null },
        positions: { status: "unknown", message: NEVER, items: [] },
        market_gate: { status: "unknown", message: NEVER, open: null },
        orders_today: { status: "ok", as_of: "2026-08-19T16:35:00+09:00", items: [] },
        autotrade: {
          status: "ok",
          as_of: "2026-08-19T16:35:00+09:00",
          state: "waiting",
          active_spec: null,
          active_spec_node_count: null,
        },
        alerts: { status: "ok", as_of: "2026-08-19T16:35:00+09:00", items: [] },
      }),
    );
  });

  it("최상위 안내와 섹션 안내가 뜨고, 실패로 그리지 않는다", async () => {
    render(<CockpitView now={NOW} />);
    expect(await screen.findAllByText(new RegExp(NEVER.slice(0, 20)))).not.toHaveLength(0);
    expect(screen.queryByText(/조회 실패 — 값을 알 수 없습니다/)).toBeNull();
  });

  it("'보유 종목이 없습니다'라고 말하지 않는다 (모르는 것이지 없는 게 아니다)", async () => {
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("보유 종목"));
    expect(screen.queryByText("보유 종목이 없습니다.")).toBeNull();
    // 반면 로컬에서 읽은 주문·알림은 진짜 0건이라 "없습니다"가 맞다.
    expect(screen.getByText("오늘 주문이 없습니다.")).toBeInTheDocument();
  });

  it("로컬 섹션은 자기 기준 시각을 따로 보여 준다", async () => {
    render(<CockpitView now={NOW} />);
    const orders = await waitFor(() => card("오늘 주문"));
    expect(within(orders).getByText(/기준 \d\d:\d\d/)).toBeInTheDocument();
  });
});

/** 백엔드 S1이 계약을 넓혔다: 상태 넷(`접수`/`접수(미체결)`/`일부 체결`/
 *  `체결`) · 체결가 vs 계획가 · 체결 수량 vs 주문 수량 · 기준선 날짜.
 *  화면이 못 따라가면 "냈다"가 "샀다"로 읽힌다. */
describe("오늘 주문 — 냈나 샀나를 화면이 가른다", () => {
  const FOUR = {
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
        filled_qty: 3,
        state: "체결",
        reason: "발굴 선정 (정렬 기준 rel_strength=1.42)",
      },
      {
        at: "09:05",
        side: "매수",
        ticker: "000660",
        qty: 4,
        price: 190500,
        plan_price: 190000,
        fill_price: 190500,
        filled_qty: 1,
        state: "일부 체결",
        reason: "발굴 선정 (정렬 기준 rel_strength=1.31)",
      },
      {
        at: "09:05",
        side: "매수",
        ticker: "035420",
        qty: 2,
        price: 205000,
        plan_price: 205000,
        fill_price: null,
        filled_qty: 0,
        state: "접수(미체결)",
        reason: "발굴 선정 (정렬 기준 rel_strength=1.20)",
      },
      {
        at: "09:05",
        side: "매수",
        ticker: "051910",
        qty: 1,
        price: 412000,
        plan_price: 412000,
        fill_price: null,
        filled_qty: null,
        state: "접수",
        reason: "발굴 선정 (정렬 기준 rel_strength=1.11)",
      },
    ],
    error: null,
  };

  function row(ticker: string): HTMLElement {
    const cell = within(card("오늘 주문")).getByText(ticker);
    const tr = cell.closest("tr");
    if (tr === null) throw new Error(`${ticker} 행이 없다`);
    return tr;
  }

  it("체결과 접수는 같은 글자로 보이지 않는다", async () => {
    getCockpitToday.mockResolvedValue(ok({ orders_today: FOUR }));
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));

    expect(within(row("005930")).getByText("체결")).toBeInTheDocument();
    expect(within(row("051910")).getByText("접수")).toBeInTheDocument();
    // 배지 class가 갈린다 — "샀다"와 "샀는지 모른다"가 같은 생김새면 안 된다.
    const filled = within(row("005930")).getByText("체결").className;
    const accepted = within(row("051910")).getByText("접수").className;
    expect(filled).not.toBe(accepted);
    // 접수 행은 체결 여부를 모른다고 **글자로도** 말한다.
    expect(within(row("051910")).getByText("체결 미확인")).toBeInTheDocument();
  });

  it("네 상태가 각자의 라벨로 나온다", async () => {
    getCockpitToday.mockResolvedValue(ok({ orders_today: FOUR }));
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));
    expect(within(row("005930")).getByText("체결")).toBeInTheDocument();
    expect(within(row("000660")).getByText("일부 체결")).toBeInTheDocument();
    expect(within(row("035420")).getByText("접수(미체결)")).toBeInTheDocument();
    expect(within(row("051910")).getByText("접수")).toBeInTheDocument();
  });

  it("부분 체결은 주문 수량과 체결 수량을 같이 보여 준다", async () => {
    getCockpitToday.mockResolvedValue(ok({ orders_today: FOUR }));
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));
    expect(within(row("000660")).getByText("4주")).toBeInTheDocument();
    expect(within(row("000660")).getByText("1주만 체결")).toBeInTheDocument();
    expect(within(row("005930")).getByText("전량 체결 (3주)")).toBeInTheDocument();
    // 물어봤는데 안 붙은 것(0주)과 안 물어본 것(미확인)은 다른 문장이다.
    expect(within(row("035420")).getByText("체결 0주")).toBeInTheDocument();
    expect(within(row("051910")).getByText("체결 미확인")).toBeInTheDocument();
  });

  it("체결 안 된 주문의 가격은 '예정'이라고 적힌다 (체결가로 안 읽힌다)", async () => {
    getCockpitToday.mockResolvedValue(ok({ orders_today: FOUR }));
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));

    // 체결된 행: 체결가가 맨 숫자, 계획가는 따로.
    expect(within(row("005930")).getByText("71,500원")).toBeInTheDocument();
    expect(within(row("005930")).getByText("계획 71,000원")).toBeInTheDocument();
    // 미체결 행: 맨 숫자가 아니다.
    expect(within(row("051910")).getByText("예정 412,000원")).toBeInTheDocument();
    expect(within(row("051910")).queryByText("412,000원")).toBeNull();
  });

  it("실패 행은 실패로 보이고 가격은 '계획'이라고 적힌다", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        orders_today: {
          status: "ok",
          items: [
            {
              at: "09:05",
              side: "매수",
              ticker: "005930",
              qty: 3,
              price: 71000,
              plan_price: 71000,
              fill_price: null,
              filled_qty: null,
              state: "실패",
              reason: "주문 거부 — 예수금 부족",
            },
          ],
          error: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));
    expect(within(row("005930")).getByText("실패")).toBeInTheDocument();
    expect(within(row("005930")).getByText("계획 71,000원")).toBeInTheDocument();
    expect(within(row("005930")).queryByText(/예정/)).toBeNull();
  });

  it("화면이 모르는 상태는 **원문 그대로** 나온다 (빈 칸이 되지 않는다)", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        orders_today: {
          status: "ok",
          items: [
            {
              at: "09:05",
              side: "매수",
              ticker: "005930",
              qty: 3,
              price: 71000,
              state: "취소 요청 중",
              reason: "",
            },
          ],
          error: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await waitFor(() => card("오늘 주문"));
    expect(within(row("005930")).getByText("취소 요청 중")).toBeInTheDocument();
    expect(within(row("005930")).getByText(/화면이 모르는 상태/)).toBeInTheDocument();
  });
});

describe("오늘 손익 — 무엇과 비교했는지가 화면에 있다", () => {
  it("기준일과 기준 금액을 적는다", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        account: {
          status: "ok",
          cash: 9500000,
          total_value: 10120000,
          pnl_today: 120000,
          pnl_today_pct: 0.012,
          baseline_date: "2026-08-18",
          baseline_value: 10000000,
          error: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });
    const account = card("계좌");
    expect(within(account).getByText(/2026-08-18/)).toBeInTheDocument();
    expect(within(account).getByText(/10,000,000원/)).toBeInTheDocument();
  });

  it("연휴 뒤 — 기준선이 전일이 아니면 그 사실을 말한다", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        account: {
          status: "ok",
          cash: 9500000,
          total_value: 10120000,
          pnl_today: 120000,
          pnl_today_pct: 0.012,
          baseline_date: "2026-08-15",
          baseline_value: 10000000,
          error: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });
    expect(within(card("계좌")).getByText(/4일 전/)).toBeInTheDocument();
    expect(within(card("계좌")).getByText(/전일이 아닙니다/)).toBeInTheDocument();
  });

  it("손익이 null이면 0원이 아니라 '모른다'로 말한다", async () => {
    getCockpitToday.mockResolvedValue(
      ok({
        account: {
          status: "ok",
          cash: 9500000,
          total_value: 10120000,
          pnl_today: null,
          pnl_today_pct: null,
          baseline_date: null,
          baseline_value: null,
          error: null,
        },
      }),
    );
    render(<CockpitView now={NOW} />);
    await screen.findByRole("heading", { name: "계좌" });
    expect(
      within(card("계좌")).getByText(/0원이라는 뜻이 아닙니다/),
    ).toBeInTheDocument();
  });
});

describe("전체 실패 — 화면이 사라지지 않는다", () => {
  it("응답을 못 받으면 실패를 말하고 다시 시도할 수단을 남긴다", async () => {
    getCockpitToday.mockRejectedValue(
      Object.assign(new Error("HTTP 502"), { status: 502 }),
    );
    render(<CockpitView now={NOW} />);

    expect(
      await screen.findByText(/오늘의 상황판 조회 실패 — 값을 알 수 없습니다/),
    ).toBeInTheDocument();
    // 기준 시각 줄과 두 버튼은 남는다 — 여기까지 사라지면 화면이 아니게 된다.
    expect(screen.getByText(/기준 시각 알 수 없음/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "지금 조회" })).toBeInTheDocument();

    getCockpitToday.mockResolvedValue(ok());
    await userEvent.setup().click(screen.getByRole("button", { name: "다시 시도" }));
    await waitFor(() =>
      expect(screen.queryByText(/오늘의 상황판 조회 실패/)).toBeNull(),
    );
    expect(within(card("계좌")).getByText("9,500,000원")).toBeInTheDocument();
  });

  it("403이면 소유자 전용이라는 사실을 적는다 (멤버가 URL로 들어온 경우)", async () => {
    getCockpitToday.mockRejectedValue(
      Object.assign(new Error("owner only"), { status: 403 }),
    );
    render(<CockpitView now={NOW} />);
    expect(await screen.findByText(/소유자 계정 전용/)).toBeInTheDocument();
  });
});
