/** 런 A/B 비교 뷰 (.scratch/product-benchmark/issues/08 B).
 *
 *  이 뷰의 계약은 두 가지다 —
 *  ① 두 런이 무엇이 달랐는지를 **스펙 데이터가** 말한다(기억이 아니라),
 *  ② 신·구 지표(metrics v1/v2)를 섞어 비교하는 사고를 UI가 막는다.
 */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { RunRecordDetail } from "./api";
import { RunCompareView } from "./RunCompareView";
import type { NodeMeta } from "./types";

const LIBRARY = [
  {
    type: "trade",
    category: "trade",
    display_name: "백테스트 매매",
    description: "",
    params_schema: {
      properties: { stop_loss_pct: { title: "손절 비율", type: "number" } },
    },
  },
  {
    type: "sector_momentum_filter",
    category: "filter",
    display_name: "④ 섹터 쏠림 필터",
    description: "",
    params_schema: {},
  },
  {
    type: "rsi_range_filter",
    category: "filter",
    display_name: "RSI 범위 필터",
    description: "",
    params_schema: {},
  },
] as unknown as NodeMeta[];

const V2_METRICS = {
  metrics_version: 2,
  total_return: 0.1,
  cagr: 0.08,
  excess_cagr: 0.02,
  max_drawdown: -0.09,
  sharpe_ratio: 1.1,
  win_rate: 0.51,
  trade_count: 66,
};

function detail(over: Partial<RunRecordDetail> = {}, summary: Record<string, unknown> = {}): RunRecordDetail {
  return {
    run_id: "20260101T000000",
    at: "2026-01-01T00:00:00+00:00",
    workspace: "user/x",
    origin: null,
    reference_time: null,
    node_row_counts: {},
    trade_summaries: [
      {
        node_id: "trade",
        metrics: V2_METRICS,
        diagnostics: {},
        equity_curve: [],
        trades: [],
        ...summary,
      },
    ],
    spec_nodes: [
      { id: "src", type: "all_market_source", params: {} },
      { id: "trade", type: "trade", params: { stop_loss_pct: 0.03 } },
    ],
    spec_edges: [{ source: "src", target: "trade" }],
    ...over,
  };
}

function diffRow(label: string): string[] {
  const row = screen.getByText(label).closest("tr");
  if (!row) throw new Error(`행 없음: ${label}`);
  return within(row).getAllByRole("cell").map((c) => c.textContent ?? "");
}

describe("RunCompareView — 지표 3열", () => {
  it("A · B · 차이를 나란히 보여준다", () => {
    const b = detail({}, {
      metrics: { ...V2_METRICS, total_return: 0.15, trade_count: 70 },
    });
    render(<RunCompareView a={detail()} b={b} library={LIBRARY} />);
    // [지표명, A, B, 차이]
    const cells = diffRow("총수익률");
    expect(cells[1]).toBe("10.00%");
    expect(cells[2]).toBe("15.00%");
    expect(cells[3]).toBe("+5.00%p"); // 차이는 부호를 항상 명시
  });

  it("한쪽이 v1 런이면 그 행은 '비교 불가' — 숫자 차이를 만들지 않는다", () => {
    // metrics_version 없음 = v1 (이벤트축 산술합·실현 기준 MDD)
    const legacy = detail({}, {
      metrics: { total_return: 0.2, max_drawdown: -0.05, win_rate: 0.48, trade_count: 37 },
    });
    render(<RunCompareView a={legacy} b={detail()} library={LIBRARY} />);
    expect(diffRow("총수익률")[3]).toBe("비교 불가");
    expect(diffRow("MDD")[3]).toBe("비교 불가");
    // 거래 집계는 정의가 그대로라 여전히 비교된다.
    expect(diffRow("거래 수")[3]).toBe("+29");
  });
});

describe("RunCompareView — 스펙 diff", () => {
  it("차이가 없으면 기간·데이터만 다르다고 명시한다", () => {
    render(<RunCompareView a={detail()} b={detail()} library={LIBRARY} />);
    expect(
      screen.getByText(/스펙 동일 — 기간 또는 데이터만 다릅니다/),
    ).toBeInTheDocument();
  });

  it("파라미터 변경을 노드 이름 · 파라미터 이름으로 읽어준다", () => {
    const b = detail({
      spec_nodes: [
        { id: "src", type: "all_market_source", params: {} },
        { id: "trade", type: "trade", params: { stop_loss_pct: 0.05 } },
      ],
    });
    render(<RunCompareView a={detail()} b={b} library={LIBRARY} />);
    expect(
      screen.getByText(/백테스트 매매\.손절 비율: 0\.03 → 0\.05/),
    ).toBeInTheDocument();
  });

  it("노드 추가·삭제를 +/− 로 나열한다", () => {
    const b = detail({
      spec_nodes: [
        { id: "src", type: "all_market_source", params: {} },
        { id: "sector", type: "sector_momentum_filter", params: {} },
        { id: "trade", type: "trade", params: { stop_loss_pct: 0.03 } },
      ],
      spec_edges: [
        { source: "src", target: "sector" },
        { source: "sector", target: "trade" },
      ],
    });
    render(<RunCompareView a={detail()} b={b} library={LIBRARY} />);
    expect(screen.getByText("+ ④ 섹터 쏠림 필터")).toBeInTheDocument();
    // 섹터 노드가 끼어들며 연결이 둘 새로 생긴다.
    expect(screen.getAllByText(/연결 추가/)).toHaveLength(2);
    expect(screen.getByText(/연결 삭제/)).toBeInTheDocument();
  });

  it("우회 상태 변경(이슈 07)을 '활성 → 우회'로 읽어준다", () => {
    const b = detail({
      spec_nodes: [
        { id: "src", type: "all_market_source", params: {} },
        { id: "trade", type: "trade", params: { stop_loss_pct: 0.03 }, disabled: true },
      ],
    });
    render(<RunCompareView a={detail()} b={b} library={LIBRARY} />);
    expect(screen.getByText("백테스트 매매: 활성 → 우회")).toBeInTheDocument();
  });
});

describe("RunCompareView — 거래 종목 diff", () => {
  it("A만 / B만 / 공통을 구분해 수익률과 함께 보여준다", () => {
    const a = detail({}, {
      trades: [
        { ticker: "005930", name: "삼성전자", return_pct: 0.05 },
        { ticker: "000660", name: "SK하이닉스", return_pct: -0.02 },
      ],
    });
    const b = detail({}, {
      trades: [
        { ticker: "005930", name: "삼성전자", return_pct: 0.01 },
        { ticker: "035720", name: "카카오", return_pct: 0.03 },
      ],
    });
    render(<RunCompareView a={a} b={b} library={LIBRARY} />);
    expect(diffRow("SK하이닉스")).toContain("A만");
    expect(diffRow("카카오")).toContain("B만");
    expect(diffRow("삼성전자")).toContain("공통");
  });
});

describe("RunCompareView — 자본곡선 오버레이", () => {
  it("곡선이 없는 런끼리는 차트 대신 사실을 적는다", () => {
    render(<RunCompareView a={detail()} b={detail()} library={LIBRARY} />);
    expect(screen.getByText(/자산곡선이 기록되지 않은 런/)).toBeInTheDocument();
  });

  it("v1 + v2 혼합이면 레거시 곡선을 빼고 그 이유를 적는다", () => {
    // v1 런에도 같은 스키마의 equity_curve가 있다 — 키가 같아 그냥 겹쳐지지만
    // 이벤트축 실현 곡선과 일별 MTM 곡선은 다른 자로 잰 그림이다.
    const legacyCurve = [
      { date: "2024-01-05", equity: 100, cumulative_return: 0, drawdown: 0 },
      { date: "2024-02-20", equity: 108, cumulative_return: 0.08, drawdown: 0 },
    ];
    const v2Curve = [
      { date: "2024-01-02", equity: 100, cumulative_return: 0, drawdown: 0 },
      { date: "2024-03-02", equity: 120, cumulative_return: 0.2, drawdown: 0 },
    ];
    const legacy = detail({}, {
      metrics: { total_return: 0.08, win_rate: 0.5, trade_count: 20 },
      equity_curve: legacyCurve,
    });
    const modern = detail({}, { equity_curve: v2Curve });
    const { container } = render(
      <RunCompareView a={legacy} b={modern} library={LIBRARY} />,
    );
    expect(
      screen.getByText(/다른 자로 잰 곡선이라 겹쳐 그리지 않습니다/),
    ).toBeInTheDocument();
    // A(레거시) 선은 아예 그리지 않는다 — 회색으로 눌러도 모양은 비교된다.
    expect(container.querySelector("[class*=lineA]")).toBeNull();
    expect(container.querySelector("[class*=lineB]")).not.toBeNull();
  });

  it("둘 다 v1이면 같은 자라 그대로 겹쳐 그린다", () => {
    const curve = [
      { date: "2024-01-02", equity: 100, cumulative_return: 0, drawdown: 0 },
      { date: "2024-03-02", equity: 110, cumulative_return: 0.1, drawdown: 0 },
    ];
    const legacyMetrics = { total_return: 0.1, win_rate: 0.5, trade_count: 20 };
    const a = detail({}, { metrics: legacyMetrics, equity_curve: curve });
    const b = detail({}, { metrics: legacyMetrics, equity_curve: curve });
    const { container } = render(<RunCompareView a={a} b={b} library={LIBRARY} />);
    expect(screen.queryByText(/겹쳐 그리지 않습니다/)).toBeNull();
    expect(container.querySelector("[class*=lineA]")).not.toBeNull();
    expect(container.querySelector("[class*=lineB]")).not.toBeNull();
  });

  it("곡선이 있으면 A·B·벤치마크 범례를 그린다", () => {
    const curve = [
      { date: "2024-01-02", equity: 100, cumulative_return: 0, drawdown: 0, benchmark_equity: 100 },
      { date: "2024-03-02", equity: 120, cumulative_return: 0.2, drawdown: 0, benchmark_equity: 104 },
    ];
    const a = detail({}, { equity_curve: curve });
    const b = detail({}, { equity_curve: curve });
    const { container } = render(<RunCompareView a={a} b={b} library={LIBRARY} />);
    expect(container.querySelector("svg")).not.toBeNull();
    // 회색 선의 출처(누구의 기간인가)를 범례가 밝힌다.
    expect(screen.getByText(/벤치마크 · A 기간/)).toBeInTheDocument();
  });
});
