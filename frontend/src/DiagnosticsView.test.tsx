import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DiagnosticsView } from "./DiagnosticsView";

const DIAGNOSTICS = {
  exit_breakdown: {
    stop_loss: { count: 66, avg_return: -0.0512 },
    take_profit: { count: 70, avg_return: 0.0483 },
  },
  payoff: {
    win_count: 72,
    loss_count: 76,
    avg_win_pct: 0.0471,
    avg_loss_pct: -0.0498,
    payoff_ratio: 0.9458,
  },
  quarter_breakdown: { "2023Q1": { trade_count: 40, avg_return: 0.012 } },
  funnel: {
    discover_passes_total: 4000,
    timing_passes_total: 400,
    slot_blocked_days: 7,
    watchlist_avg_size: 20,
    watchlist_max_size: 55,
    entry_count: 148,
  },
};

describe("DiagnosticsView", () => {
  it("4블록을 모두 그리고 손절:익절·전환율을 병기한다", () => {
    render(<DiagnosticsView rows={[{ diagnostics: DIAGNOSTICS }]} />);
    expect(screen.getByText("층별 통과량 (발굴 → 진입)")).toBeInTheDocument();
    expect(screen.getByText("청산 사유 분포")).toBeInTheDocument();
    expect(screen.getByText("손익비")).toBeInTheDocument();
    expect(screen.getByText("분기별")).toBeInTheDocument();
    expect(screen.getByText(/손절:익절 66:70/)).toBeInTheDocument();
    expect(screen.getByText(/슬롯 부족으로 진입 못한 날 7일/)).toBeInTheDocument();
  });

  function renderFunnel(funnel: Record<string, number>) {
    return render(<DiagnosticsView rows={[{ diagnostics: { funnel } }]} />);
  }

  /** 화면에 뜬 "X 대비 Y%" 문구 전부 — 비율이 어디에 붙었는지 감시한다. */
  function ratioTexts(container: HTMLElement): string[] {
    return Array.from(container.querySelectorAll("span"))
      .map((el) => el.textContent ?? "")
      .filter((t) => / 대비 /.test(t));
  }

  it("실데이터 — 비율은 타점→진입 하나뿐, 나머지는 수준 표기", () => {
    // backend/.cache/run_history.jsonl의 실제 funnel. 옛 구현은 타점 단계에
    // "발굴 대비 315%"(그 뒤엔 6.70%)를 찍었지만 둘 다 나눌 수 없는 쌍이다.
    const { container } = renderFunnel({
      discover_passes_total: 1030,
      watchlist_avg_size: 21.875,
      watchlist_max_size: 45,
      timing_passes_total: 69,
      entry_count: 37,
    });
    expect(ratioTexts(container)).toEqual(["타점 통과 대비 53.62%"]);
    expect(screen.getByText("일평균 21.9 · 최대 45")).toBeInTheDocument();
    expect(screen.queryByText(/315/)).toBeNull();
    expect(screen.queryByText(/6\.70/)).toBeNull();
  });

  it("반례 회귀 — 타점(30) > 발굴(10)이어도 화면에 300%가 없다", () => {
    // 리뷰어가 max_positions=1·interval=20·hold_days=1로 실제 실행해 얻은 funnel.
    const { container } = renderFunnel({
      discover_passes_total: 10,
      watchlist_avg_size: 1,
      timing_passes_total: 30,
      watchlist_max_size: 4,
      entry_count: 10,
    });
    expect(screen.queryByText(/300/)).toBeNull();
    expect(ratioTexts(container)).toEqual(["타점 통과 대비 33.33%"]);
    // 나눌 수 없는 층은 "무엇을 언제마다 센 값인지"를 대신 밝힌다.
    expect(screen.getByText("발굴 배치 합")).toBeInTheDocument(); // 단위 태그
    expect(screen.getByText("영업일 누적")).toBeInTheDocument();
    expect(screen.getByText("발굴 주기마다 집계")).toBeInTheDocument(); // 집계 주기
    expect(screen.getByText("영업일마다 재집계")).toBeInTheDocument();
    expect(screen.getByText("일평균 1 · 최대 4")).toBeInTheDocument();
  });

  it("없는 블록은 조용히 생략한다 (funnel 없는 런)", () => {
    const { exit_breakdown } = DIAGNOSTICS;
    render(<DiagnosticsView rows={[{ diagnostics: { exit_breakdown } }]} />);
    expect(screen.queryByText("발굴 → 진입 퍼널")).toBeNull();
    expect(screen.getByText("청산 사유 분포")).toBeInTheDocument();
  });

  it("diagnostics가 없으면 아무것도 렌더하지 않는다", () => {
    const { container } = render(<DiagnosticsView rows={[{ ticker: "005930" }]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
