/** 자동매매 모달이 **장애 앞에서** 어떻게 행동하는가 (감사 마찰 #1·#2·#4·D8).
 *
 *  감사가 실측한 화면(shots/03)이 이 테스트들의 반례다: KIS 잔고조회 1건이
 *  레이트 리밋에 걸리자 상태·활성스펙·주문·체결이 **전부 "없음"**으로 찍혔고,
 *  그 화면에서 킬 스위치가 회색으로 죽어 있었다. 정상 무거래와 구분되지 않는
 *  거짓말이었고, 끄고 싶은 순간에 끌 수 없었다.
 *
 *  여기서 고정하는 넷:
 *   #1 조회가 실패해도 **중지는 눌린다**
 *   #2 실패한 조회만 "실패"라고 말하고, 나머지 섹션은 살아 있다
 *   #4 활성화는 확인을 거치고, 중지는 거치지 않는다
 *   D8 모달을 여는 것만으로 KIS를 부르지 않는다
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AutotradeModal } from "./AutotradeModal";
import type { AutotradeStatus, PipelineSpec } from "./types";

const api = vi.hoisted(() => ({
  getAutotradeStatus: vi.fn(),
  getActiveSpec: vi.fn(),
  getRecentOrders: vi.fn(),
  getRecentFills: vi.fn(),
  getPaperBalance: vi.fn(),
  putActiveSpec: vi.fn(),
  deleteActiveSpec: vi.fn(),
}));

vi.mock("./api", () => api);

const RUNNING: AutotradeStatus = {
  active: true,
  stopped: false,
  stopped_reason: null,
  last_processed_trade_day: "2026-08-18",
  has_active_spec: true,
  active_spec_key: "user/jeonhwang-v1",
  active_spec_activated_at: "2026-08-19T07:05:00+00:00",
};

const SPEC: PipelineSpec = {
  nodes: [
    { id: "src", type: "custom_tickers_source", params: {} },
    {
      id: "tr",
      type: "trade",
      params: { mode: "실테스트", max_positions: 1, stop_loss_pct: 0.05 },
    },
  ],
  edges: [{ source: "src", target: "tr" }],
};

/** 감사 화면의 실패 그대로 — KIS 레이트 리밋. */
const KIS_DOWN = new Error("HTTP 500: EGW00201 초당 거래건수를 초과하였습니다");

function renderModal() {
  render(
    <AutotradeModal
      open
      onClose={() => {}}
      buildActivationSpec={() => ({ spec: SPEC })}
    />,
  );
}

function section(title: RegExp | string): HTMLElement {
  return screen.getByRole("heading", { name: title }).closest("section")!;
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.getAutotradeStatus.mockResolvedValue(RUNNING);
  api.getActiveSpec.mockResolvedValue(SPEC);
  api.getRecentOrders.mockResolvedValue({ items: [] });
  api.getRecentFills.mockResolvedValue({ kis_connected: true, items: [] });
  api.getPaperBalance.mockResolvedValue({ kis_connected: true, items: [] });
  api.putActiveSpec.mockResolvedValue(RUNNING);
  api.deleteActiveSpec.mockResolvedValue({ ...RUNNING, active: false });
});

afterEach(() => vi.restoreAllMocks());

describe("마찰 #1 — 킬 스위치는 장애와 무관하게 살아 있다", () => {
  it("상태 조회가 실패해도 중지를 누를 수 있다", async () => {
    api.getAutotradeStatus.mockRejectedValue(KIS_DOWN);
    renderModal();
    const stop = await screen.findByRole("button", { name: "자동매매 중지" });

    await waitFor(() => expect(stop).not.toBeDisabled());
    await userEvent.click(stop);
    await waitFor(() => expect(api.deleteActiveSpec).toHaveBeenCalledTimes(1));
  });

  it("첫 응답 전(로딩 중)에도 잠기지 않는다 — 모르면 끌 수 있어야 한다", () => {
    api.getAutotradeStatus.mockReturnValue(new Promise(() => {}));
    renderModal();
    expect(
      screen.getByRole("button", { name: "자동매매 중지" }),
    ).not.toBeDisabled();
  });

  it("중지는 확인 대화상자를 띄우지 않는다 — 안전한 방향엔 마찰 없음", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderModal();
    await userEvent.click(
      await screen.findByRole("button", { name: "자동매매 중지" }),
    );
    await waitFor(() => expect(api.deleteActiveSpec).toHaveBeenCalled());
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it("활성 스펙이 없다는 것을 **확실히 알 때만** 잠긴다", async () => {
    api.getAutotradeStatus.mockResolvedValue({
      active: false,
      stopped: false,
      stopped_reason: null,
      last_processed_trade_day: null,
      has_active_spec: false,
    });
    api.getActiveSpec.mockResolvedValue(null);
    renderModal();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "자동매매 중지" }),
      ).toBeDisabled(),
    );
  });
});

describe("마찰 #2 — 실패와 없음을 화면에서 가른다", () => {
  it("상태 조회 실패는 '비활성'이 아니라 '연결 끊김'이다", async () => {
    api.getAutotradeStatus.mockRejectedValue(KIS_DOWN);
    renderModal();

    const s = section("상태");
    await waitFor(() =>
      expect(within(s).getByText("연결 끊김")).toBeTruthy(),
    );
    // 감사 화면의 거짓말이 되살아나지 않는지 — 모달 전체에서 확인한다.
    expect(screen.queryByText("비활성")).toBeNull();
    expect(within(s).getByText(/조회 실패/)).toBeTruthy();
    expect(within(s).getByText(/EGW00201/)).toBeTruthy();
  });

  it("주문 조회만 깨져도 상태·활성 스펙은 그대로 보인다 (Promise.all 결합 해제)", async () => {
    api.getRecentOrders.mockRejectedValue(KIS_DOWN);
    renderModal();

    await waitFor(() =>
      expect(within(section("상태")).getByText("가동 중")).toBeTruthy(),
    );
    expect(within(section("활성 스펙")).getByText(/노드 2개/)).toBeTruthy();

    const orders = section(/최근 주문 시도/);
    expect(within(orders).getByText(/조회 실패/)).toBeTruthy();
    // "주문 기록 없음"으로 찍히던 자리 — 없다고 말하지 않는다.
    expect(within(orders).queryByText("주문 기록 없음")).toBeNull();
  });

  it("활성 스펙 조회만 깨져도 상태 배지는 살아 있다", async () => {
    api.getActiveSpec.mockRejectedValue(KIS_DOWN);
    renderModal();

    await waitFor(() =>
      expect(within(section("상태")).getByText("가동 중")).toBeTruthy(),
    );
    const spec = section("활성 스펙");
    expect(within(spec).getByText(/조회 실패/)).toBeTruthy();
    expect(within(spec).queryByText(/활성 스펙 없음/)).toBeNull();
  });

  it("정상 무거래는 여전히 '없음'이라고 말한다", async () => {
    renderModal();
    await waitFor(() =>
      expect(
        within(section(/최근 주문 시도/)).getByText("주문 기록 없음"),
      ).toBeTruthy(),
    );
  });
});

describe("마찰 #4 — 활성화에는 확인이 붙는다", () => {
  it("확인을 취소하면 PUT까지 가지 않는다", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderModal();
    await userEvent.click(
      await screen.findByRole("button", { name: /현재 캔버스 활성화/ }),
    );
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(api.putActiveSpec).not.toHaveBeenCalled();
  });

  it("확인 문구가 계좌·스펙·다음 실행 시각을 적는다", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderModal();
    // 기존 활성 스펙 유무를 문구가 말하려면 그 조회 결과를 기다려야 한다.
    await screen.findByText(/노드 2개/);
    await userEvent.click(
      screen.getByRole("button", { name: /현재 캔버스 활성화/ }),
    );

    const text = confirmSpy.mock.calls[0][0] as string;
    expect(text).toContain("KIS 모의계좌");
    expect(text).toContain("노드 2개");
    expect(text).toContain("실테스트");
    expect(text).toContain("다음 무인 실행:");
    expect(text).toContain("교체");
  });

  it("확인을 통과하면 활성화된다", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderModal();
    await userEvent.click(
      await screen.findByRole("button", { name: /현재 캔버스 활성화/ }),
    );
    await waitFor(() => expect(api.putActiveSpec).toHaveBeenCalledTimes(1));
  });
});

describe("D8 — 모달을 여는 것만으로 KIS를 부르지 않는다", () => {
  it("열었을 때 나가는 조회는 로컬 3종뿐", async () => {
    renderModal();
    await screen.findByText("가동 중");
    expect(api.getAutotradeStatus).toHaveBeenCalled();
    expect(api.getActiveSpec).toHaveBeenCalled();
    expect(api.getRecentOrders).toHaveBeenCalled();
    expect(api.getPaperBalance).not.toHaveBeenCalled();
    expect(api.getRecentFills).not.toHaveBeenCalled();
  });

  it("새로고침도 KIS를 부르지 않는다", async () => {
    renderModal();
    await screen.findByText("가동 중");
    await userEvent.click(screen.getByRole("button", { name: "새로고침" }));
    await waitFor(() =>
      expect(api.getAutotradeStatus).toHaveBeenCalledTimes(2),
    );
    expect(api.getPaperBalance).not.toHaveBeenCalled();
  });

  it("잔고는 명시적으로 눌러야 조회된다", async () => {
    renderModal();
    const balance = section(/모의 잔고/);
    expect(within(balance).getByText(/자동으로 조회하지 않습니다/)).toBeTruthy();

    await userEvent.click(within(balance).getByRole("button"));
    await waitFor(() => expect(api.getPaperBalance).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(within(balance).getByText("보유 없음")).toBeTruthy(),
    );
  });

  it("KIS 조회 실패는 '보유 없음'이 아니라 '조회 실패'다", async () => {
    api.getPaperBalance.mockRejectedValue(KIS_DOWN);
    renderModal();
    const balance = section(/모의 잔고/);
    await userEvent.click(within(balance).getByRole("button"));

    await waitFor(() =>
      expect(within(balance).getByText(/조회 실패/)).toBeTruthy(),
    );
    expect(within(balance).queryByText("보유 없음")).toBeNull();
  });
});
