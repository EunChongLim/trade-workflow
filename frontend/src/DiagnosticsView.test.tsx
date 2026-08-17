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
    expect(screen.getByText("발굴 → 진입 퍼널")).toBeInTheDocument();
    expect(screen.getByText("청산 사유 분포")).toBeInTheDocument();
    expect(screen.getByText("손익비")).toBeInTheDocument();
    expect(screen.getByText("분기별")).toBeInTheDocument();
    expect(screen.getByText(/손절:익절 66:70/)).toBeInTheDocument();
    expect(screen.getByText(/슬롯 부족으로 진입 못한 날 7일/)).toBeInTheDocument();
  });

  it("실데이터 회귀 — 단위가 다른 단계는 전환율 대신 수준(일평균·최대) 표기", () => {
    // backend/.cache/run_history.jsonl의 실제 funnel. 옛 구현은 여기서
    // 타점 단계에 "315.43%"를 찍어 "깔때기가 불어난다"고 오독하게 만들었다.
    render(
      <DiagnosticsView
        rows={[
          {
            diagnostics: {
              funnel: {
                discover_passes_total: 1030,
                watchlist_avg_size: 21.875,
                watchlist_max_size: 45,
                timing_passes_total: 69,
                entry_count: 37,
              },
            },
          },
        ]}
      />,
    );
    expect(screen.getByText("발굴 통과 대비 6.70%")).toBeInTheDocument();
    expect(screen.getByText("타점 통과 대비 53.62%")).toBeInTheDocument();
    expect(screen.getByText("일평균 21.9 · 최대 45")).toBeInTheDocument();
    expect(screen.queryByText(/315/)).toBeNull();
    // 관심종목 대비 비율은 어떤 형태로도 화면에 없어야 한다.
    expect(screen.queryByText(/관심종목 대비/)).toBeNull();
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
