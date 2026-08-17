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

/** 라벨로 지표 카드를 찾아 값·툴팁을 읽는다 (CSS 모듈은 vitest에서 비활성). */
function card(container: HTMLElement, label: string) {
  const labelEl = [...container.querySelectorAll("div")].find(
    (d) => d.children.length === 0 && d.textContent === label,
  );
  if (!labelEl?.parentElement) throw new Error(`카드 없음: ${label}`);
  const box = labelEl.parentElement;
  return {
    value: box.children[1]?.textContent ?? "",
    hint: box.getAttribute("title") ?? "",
  };
}

describe("BacktestMetricsView — 자산 소진 런의 비율 지표", () => {
  const depleted = {
    equity_depleted: true,
    cagr: undefined,
    sharpe_ratio: -37.04,
    sortino_ratio: -14.59,
  };

  it("표본이 잘렸으면 샤프·소르티노를 CAGR과 같이 비운다", () => {
    // 배너가 "정의되지 않거나 표본이 잘렸다"고 말하면서 카드가 소수점까지
    // 숫자를 보여주면 배너와 카드가 서로 다른 말을 한다.
    const { container } = render(<BacktestMetricsView rows={[row(depleted)]} />);
    expect(card(container, "샤프").value).toBe("—");
    expect(card(container, "소르티노").value).toBe("—");
    expect(card(container, "CAGR").value).toBe("—");
  });

  it("원값은 버리지 않고 카드 툴팁에 남긴다 (진단용)", () => {
    const { container } = render(<BacktestMetricsView rows={[row(depleted)]} />);
    expect(card(container, "샤프").hint).toContain("표본 절단");
    expect(card(container, "샤프").hint).toContain("-37.04");
    expect(card(container, "소르티노").hint).toContain("-14.59");
  });

  it("누적 수익률·MDD는 그대로 읽을 수 있다", () => {
    const { container } = render(<BacktestMetricsView rows={[row(depleted)]} />);
    expect(card(container, "누적 수익률").value).toBe("10.00%");
    expect(card(container, "MDD").value).toBe("-5.00%");
  });

  it("중간에만 소진돼 CAGR·칼마가 숫자로 나오는 런도 함께 비운다", () => {
    // 배너는 CAGR도 "정의되지 않거나 표본이 잘렸다"고 말한다. 곡선이 0을
    // 찍었다가 회복해 성장률이 계산돼도 그 표본은 여전히 잘린 표본이다.
    const { container } = render(
      <BacktestMetricsView
        rows={[row({ ...depleted, cagr: 0.42, calmar_ratio: 3.1 })]}
      />,
    );
    expect(card(container, "CAGR").value).toBe("—");
    expect(card(container, "칼마").value).toBe("—");
    expect(card(container, "CAGR").hint).toContain("42.00%");
  });

  it("정상 런은 값을 그대로 보여준다", () => {
    const { container } = render(<BacktestMetricsView rows={[row()]} />);
    expect(card(container, "샤프").value).toBe("1.20");
    expect(card(container, "샤프").hint).not.toContain("표본 절단");
  });
});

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
