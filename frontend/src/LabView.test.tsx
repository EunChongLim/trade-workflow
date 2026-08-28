import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { RunHistoryItem, RunRecordDetail } from "./api";
import { LabView } from "./LabView";

const getRunRecord = vi.fn();

vi.mock("./api", () => ({
  getRunRecord: (...args: unknown[]) => getRunRecord(...args),
}));

function run(runId: string, overrides: Partial<RunHistoryItem> = {}): RunHistoryItem {
  return {
    run_id: runId,
    at: "2026-08-20T01:00:00+00:00",
    workspace: "user/x",
    origin: null,
    reference_time: null,
    start_date: "2023-01-01",
    end_date: "2024-12-31",
    experiment_index: 3,
    in_sample_repeat: 1,
    summary: {
      total_return: 0.1,
      cagr: 0.05,
      excess_cagr: 0.01,
      max_drawdown: -0.08,
      sharpe_ratio: 1.1,
      win_rate: 0.5,
      trade_count: 40,
      metrics_version: 2,
    },
    ...overrides,
  };
}

function detail(runId: string): RunRecordDetail {
  return {
    run_id: runId,
    at: "2026-08-20T01:00:00+00:00",
    workspace: "user/x",
    origin: null,
    reference_time: null,
    node_row_counts: {},
    trade_summaries: [
      {
        node_id: "trade",
        metrics: { metrics_version: 2, total_return: 0.1, trade_count: 40 },
        diagnostics: {},
        equity_curve: [],
        trades: [],
      },
    ],
    spec_nodes: [{ id: "trade", type: "trade", params: {} }],
    spec_edges: [],
  };
}

describe("연구실", () => {
  it("아직 조회한 적 없으면 '실패'가 아니라 '아직 불러오지 않았다'고 말한다", () => {
    // unknown = "아직 조회한 적 없음"이지 "아직 실행한 적 없음"이 아니다 —
    // 조회 중인데 "실행한 적 없다"고 말하면 세상에 대한 거짓 주장이 된다
    // (리뷰 Minor 1, 3분법 정의 위반).
    render(<LabView runs={[]} runsStatus="unknown" selectedRun={null} />);
    expect(screen.getByText(/아직 불러오지 않았습니다/)).toBeInTheDocument();
    expect(screen.queryByText(/실패/)).not.toBeInTheDocument();
  });

  it("조회 실패는 실패라고 말한다 — 없다는 뜻이 아니라고 덧붙인다", () => {
    render(<LabView runs={[]} runsStatus="error" runsError="디스크 오류" selectedRun={null} />);
    expect(screen.getByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
  });

  it("실험이 0건이면 '없음'이다", () => {
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} />);
    expect(screen.getByText(/실험이 없습니다/)).toBeInTheDocument();
  });

  it("이번 대화 실행 횟수를 보여준다", () => {
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} runCountThisSession={4} />);
    expect(screen.getByText(/이번 대화 실행 4회/)).toBeInTheDocument();
  });
});

describe("연구실 — 모바일 [대화]↔[결과] 전환 (모바일 원격 접속 스펙)", () => {
  // 폰 폭에서는 2열이 안 들어가 하단 탭으로 한 열씩 보여준다. 어느 열이
  // 보이는지는 루트의 data-mobile-pane 속성이 결정하고(CSS가 이 속성으로
  // 반대쪽 열을 숨긴다), 데스크톱에서는 탭바 자체가 CSS로 숨어 이 상태가
  // 화면에 영향을 주지 않는다 — 그래서 컴포넌트는 뷰포트를 몰라도 된다.
  it("기본은 [대화]이고, [결과]를 누르면 거울 열로 전환된다", async () => {
    const user = userEvent.setup();
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} />);

    const region = screen.getByRole("region", { name: "연구실" });
    expect(region).toHaveAttribute("data-mobile-pane", "chat");

    const nav = screen.getByRole("navigation", { name: "모바일 화면 전환" });
    const chatTab = within(nav).getByRole("button", { name: "대화" });
    const mirrorTab = within(nav).getByRole("button", { name: "결과" });
    expect(chatTab).toHaveAttribute("aria-current", "page");

    await user.click(mirrorTab);
    expect(region).toHaveAttribute("data-mobile-pane", "mirror");
    expect(mirrorTab).toHaveAttribute("aria-current", "page");
    expect(chatTab).not.toHaveAttribute("aria-current");

    await user.click(chatTab);
    expect(region).toHaveAttribute("data-mobile-pane", "chat");
  });
});

describe("연구실 — 실험 목록과 거울", () => {
  beforeEach(() => {
    getRunRecord.mockReset();
  });

  it("실험 목록 탭에서 런을 고르면 onSelectRun을 부른다", async () => {
    const user = userEvent.setup();
    const onSelectRun = vi.fn();
    render(
      <LabView
        runs={[run("r1")]}
        runsStatus="ok"
        selectedRun={null}
        onSelectRun={onSelectRun}
      />,
    );
    await user.click(screen.getByRole("button", { name: "실험 목록" }));
    await user.click(screen.getByRole("button", { name: /3번째/ }));
    expect(onSelectRun).toHaveBeenCalledWith("r1");
  });

  it("AI 대리 실행(ai/*) 런은 순번 대신 출처를 밝힌다 (이슈 09)", async () => {
    // workspace ≠ origin = 이 대화에서 시켜 다른 캔버스(ai/exp-1)에서 돈 런.
    // "1번째"는 ai/ 캔버스의 순번이라 이 목록에선 오해를 부른다 — 대신
    // 어디서 돌았는지를 말한다. 클릭·선택은 일반 런과 동일하게 동작한다.
    const user = userEvent.setup();
    const onSelectRun = vi.fn();
    render(
      <LabView
        runs={[run("r9", { workspace: "ai/exp-1", origin: "user/x", experiment_index: 1 })]}
        runsStatus="ok"
        selectedRun={null}
        onSelectRun={onSelectRun}
      />,
    );
    await user.click(screen.getByRole("button", { name: "실험 목록" }));
    const item = screen.getByRole("button", { name: /AI 실행 · ai\/exp-1/ });
    expect(screen.queryByRole("button", { name: /1번째/ })).not.toBeInTheDocument();
    await user.click(item);
    expect(onSelectRun).toHaveBeenCalledWith("r9");
  });

  it("같은 구간을 반복 실행한 런은 몇 회째인지 보여준다 (과최적화 단서)", async () => {
    const user = userEvent.setup();
    render(
      <LabView
        runs={[run("r1", { in_sample_repeat: 3 })]}
        runsStatus="ok"
        selectedRun={null}
      />,
    );
    await user.click(screen.getByRole("button", { name: "실험 목록" }));
    expect(screen.getByText(/같은 구간 3회째/)).toBeInTheDocument();
  });

  it("런을 선택하면 상세를 읽어와 지표를 보여준다", async () => {
    getRunRecord.mockResolvedValue(detail("r1"));
    render(<LabView runs={[run("r1")]} runsStatus="ok" selectedRun={run("r1")} />);
    expect(await screen.findByText("수익")).toBeInTheDocument();
    expect(getRunRecord).toHaveBeenCalledWith("r1");
  });

  it("런 상세 조회가 실패하면 '없음'이 아니라 '실패'라고 말한다", async () => {
    getRunRecord.mockRejectedValue(new Error("HTTP 502"));
    render(<LabView runs={[run("r1")]} runsStatus="ok" selectedRun={run("r1")} />);
    expect(await screen.findByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 502/)).toBeInTheDocument();
  });

  it("다른 런으로 선택이 바뀌면 새 런의 상세를 다시 읽는다", async () => {
    getRunRecord.mockResolvedValue(detail("r2"));
    const { rerender } = render(
      <LabView runs={[run("r1"), run("r2")]} runsStatus="ok" selectedRun={run("r1")} />,
    );
    await waitFor(() => expect(getRunRecord).toHaveBeenCalledWith("r1"));
    rerender(
      <LabView runs={[run("r1"), run("r2")]} runsStatus="ok" selectedRun={run("r2")} />,
    );
    await waitFor(() => expect(getRunRecord).toHaveBeenCalledWith("r2"));
  });
});
