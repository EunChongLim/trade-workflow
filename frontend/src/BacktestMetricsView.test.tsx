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

/** 가정 배너의 `dt` 라벨에 대응하는 `dd` 본문을 읽는다. */
function item(container: HTMLElement, label: string) {
  const dts = [...container.querySelectorAll("dt")];
  const i = dts.findIndex((dt) => dt.textContent === label);
  if (i < 0) throw new Error(`항목 없음: ${label}`);
  return container.querySelectorAll("dd")[i]?.textContent ?? "";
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

  // jsdom은 닫힌 <details>의 자식도 그대로 렌더한다 — getByText만으로는
  // "펼쳐야 보인다"가 검증되지 않는다(open을 true로 바꿔도 똑같이 통과).
  // 진짜 계약은 **4항목이 details 안에 들어 있다**는 것: 밖으로 새면 접힘이
  // 무의미해진다.
  it("기본은 접힘이고, 4항목이 전부 details 안에 들어 있다", () => {
    const { container } = render(<BacktestMetricsView rows={[row()]} />);
    const details = container.querySelector("details");
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);
    for (const label of ["거래비용", "체결 가정", "생존편향", "지표 기준"]) {
      const el = screen.getByText(label);
      expect(details?.contains(el), `"${label}"이 details 밖에 있다`).toBe(true);
    }
    // 4항목은 접혀도 보이는 summary가 아니라 그 **바깥 본문**에 있어야 한다.
    // (문자열 비교는 못 쓴다 — 요약 한 줄이 "생존편향 있음"처럼 같은 낱말을 쓴다.
    //  잰다면 엘리먼트 위치를 재야 한다.)
    const summary = details?.querySelector("summary");
    expect(summary).not.toBeNull();
    for (const label of ["거래비용", "체결 가정", "생존편향", "지표 기준"]) {
      expect(
        summary?.contains(screen.getByText(label)),
        `"${label}" 항목이 summary 안에 있어 접어도 보인다`,
      ).toBe(false);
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

  it("생존편향 항목은 코드로 확인된 것만 말한다 — 상장폐지 O, 거래정지 X", () => {
    // .mst 마스터엔 거래정지 여부 필드가 없어 정지 종목은 유니버스에 그대로
    // 남는다. 확인 안 된 항목을 고지에 붙이면 배너 전체의 신뢰가 깎인다.
    const { container } = render(<BacktestMetricsView rows={[row()]} />);
    expect(item(container, "생존편향")).toContain("상장폐지");
    expect(item(container, "생존편향")).toContain("현재 상장 종목");
    expect(item(container, "생존편향")).not.toContain("거래정지");
  });

  it("거래정지의 실제 영향은 체결 가정 항목이 맡는다", () => {
    const { container } = render(<BacktestMetricsView rows={[row()]} />);
    expect(item(container, "체결 가정")).toContain("거래정지");
    expect(item(container, "체결 가정")).toContain("보유는 연장");
  });

  it("assumptions가 없는 구버전 기록엔 배너를 그리지 않는다", () => {
    const { container } = render(
      <BacktestMetricsView rows={[row({ assumptions: undefined })]} />,
    );
    expect(container.querySelector("details")).toBeNull();
    expect(screen.queryByText(/가정: 왕복 비용/)).toBeNull();
  });
});

describe("BacktestMetricsView — 실험 카운터·과최적화 배지 (이슈 06 C)", () => {
  it("런에 실린 순번을 배지로 — 결과 패널이 이력을 다시 묻지 않는다", () => {
    render(
      <BacktestMetricsView
        rows={[
          row({
            experiment: {
              index: 7,
              in_sample_repeat: 1,
              period_start: "2023-01-02",
              period_end: "2024-12-30",
            },
          }),
        ]}
      />,
    );
    expect(screen.getByText(/이 캔버스에서 7번째 백테스트/)).toBeTruthy();
    expect(screen.getByText(/2023-01-02 ~ 2024-12-30/)).toBeTruthy();
  });

  it("거래 30건 미만이면 표본 부족 배지 — 차단하지는 않는다", () => {
    render(<BacktestMetricsView rows={[row({ trade_count: 4 })]} />);
    expect(screen.getByText(/표본 부족: 거래 4건/)).toBeTruthy();
    expect(screen.getByText("승률")).toBeTruthy(); // 지표 카드는 그대로 보인다
  });

  it("연율화 샤프 3 초과면 과최적화 의심 배지", () => {
    render(<BacktestMetricsView rows={[row({ sharpe_ratio: 4.2 })]} />);
    expect(screen.getByText(/비현실적 샤프 4.2/)).toBeTruthy();
  });

  it("v1 런(metrics_version 없음)의 샤프에는 배지를 달지 않는다", () => {
    render(
      <BacktestMetricsView
        rows={[row({ metrics_version: undefined, sharpe_ratio: 9 })]}
      />,
    );
    expect(screen.queryByText(/비현실적 샤프/)).toBeNull();
  });

  it("같은 구간 반복이면 OOS 미검증 배지", () => {
    render(
      <BacktestMetricsView
        rows={[
          row({
            experiment: {
              index: 5,
              in_sample_repeat: 4,
              period_start: "2023-01-02",
              period_end: "2024-12-30",
            },
          }),
        ]}
      />,
    );
    expect(screen.getByText(/in-sample 반복 4회/)).toBeTruthy();
  });
});

describe("BacktestMetricsView — 월별 표·드로다운 표 (이슈 06 A·B)", () => {
  const withCurveExtras = row({
    trade_count: 40,
    monthly_returns: { "2024": { "01": 0.05, YTD: 0.05 } },
    drawdown_events: [
      {
        peak_date: "2024-03-04",
        trough_date: "2024-03-20",
        recovery_date: "2024-05-02",
        depth: -0.12,
        duration_days: 12,
        recovery_days: 29,
      },
      {
        peak_date: "2024-08-01",
        trough_date: "2024-08-20",
        recovery_date: null,
        depth: -0.07,
        duration_days: 14,
        recovery_days: null,
      },
    ],
  });

  it("월별 수익률 표를 함께 그린다", () => {
    render(<BacktestMetricsView rows={[withCurveExtras]} />);
    expect(screen.getByText("월별 수익률")).toBeTruthy();
    expect(screen.getByText("2024")).toBeTruthy();
  });

  it("드로다운 표에 고점·저점·회복·깊이·기간이 있다", () => {
    render(<BacktestMetricsView rows={[withCurveExtras]} />);
    expect(screen.getByText("2024-03-04")).toBeTruthy();
    expect(screen.getByText("-12.00%")).toBeTruthy();
    expect(screen.getByText("29일")).toBeTruthy();
  });

  it("미회복 구간은 회복일·회복 소요일을 '미회복'으로", () => {
    render(<BacktestMetricsView rows={[withCurveExtras]} />);
    expect(screen.getAllByText("미회복").length).toBe(2); // 회복일 + 소요일
  });

  it("데이터가 없는 런은 두 표 모두 그리지 않는다", () => {
    render(<BacktestMetricsView rows={[row()]} />);
    expect(screen.queryByText("월별 수익률")).toBeNull();
    expect(screen.queryByText("드로다운 구간")).toBeNull();
  });
});
