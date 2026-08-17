/** 가정 고지 배너 렌더 (.scratch/product-benchmark/issues/03 B).
 *
 *  배너의 계약은 "값을 지어내지 않는다" — 결과에 실려 온 파라미터만 보여주고,
 *  없으면 배너 자체가 뜨지 않는다.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BacktestMetricsView } from "./BacktestMetricsView";

function row(overrides: Record<string, unknown> = {}) {
  return {
    metrics: {
      total_return: 0.1,
      max_drawdown: -0.05,
      sharpe_ratio: 1.2,
      win_rate: 0.5,
      trade_count: 4,
      avg_return: 0.02,
      avg_hold_days: 3,
      metrics_version: 2,
      equity_basis: "slot",
      assumptions: {
        commission_pct: 0.00015,
        tax_pct: 0.002,
        slippage_pct: 0,
        entry_rule: "next_day_open",
        entry_limit_pct: null,
        take_profit_pct: 0.05,
      },
      ...overrides,
    },
  };
}

describe("BacktestMetricsView — 가정 고지 배너", () => {
  it("요약 한 줄에 왕복 비용·체결 규칙·생존편향이 있다", () => {
    render(<BacktestMetricsView rows={[row()]} />);
    const summary = screen.getByText(/가정: 왕복 비용/);
    expect(summary.textContent).toContain("0.23%");
    expect(summary.textContent).toContain("익일 시가 체결");
    expect(summary.textContent).toContain("생존편향 있음");
  });

  it("기본은 접힘 — 펼쳐야 4항목이 보인다", () => {
    const { container } = render(<BacktestMetricsView rows={[row()]} />);
    expect(container.querySelector("details")?.open).toBe(false);
    for (const label of ["거래비용", "체결 가정", "생존편향", "지표 기준"]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
  });

  it("익절 목표가 있으면 비용이 목표의 몇 %인지 밝힌다", () => {
    render(<BacktestMetricsView rows={[row()]} />);
    expect(screen.getByText("4.6%")).toBeTruthy();
  });

  it("슬리피지를 켜면 왕복 비용이 그만큼 커진다 (값은 결과에서 읽는다)", () => {
    render(
      <BacktestMetricsView
        rows={[
          row({
            assumptions: {
              commission_pct: 0.00015,
              tax_pct: 0.002,
              slippage_pct: 0.001,
              entry_rule: "limit_price",
              entry_limit_pct: -0.02,
              take_profit_pct: null,
            },
          }),
        ]}
      />,
    );
    const summary = screen.getByText(/가정: 왕복 비용/);
    expect(summary.textContent).toContain("0.43%");
    expect(summary.textContent).toContain("익일 지정가 체결 (시가 대비 -2.00%)");
  });

  it("assumptions가 없는 구버전 기록엔 배너를 그리지 않는다", () => {
    const { container } = render(
      <BacktestMetricsView rows={[row({ assumptions: undefined })]} />,
    );
    expect(container.querySelector("details")).toBeNull();
    expect(screen.queryByText(/가정: 왕복 비용/)).toBeNull();
  });
});
