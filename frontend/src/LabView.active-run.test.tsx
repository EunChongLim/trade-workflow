/** 연구실의 "지금 도는 백테스트" 폴링 (Task C2, C1 리뷰 Critical 2건 회신).
 *
 *  run_backtest가 턴 밖 배경 스레드로 옮겨가면서(Task C1) 채팅 ⏹는 도는
 *  계산에 안 닿고, 결과는 대화가 아니라 GET /runs/active에서 나온다.
 *  여기서 고정하는 계약:
 *  - showActiveRun이 꺼져 있으면 조회 자체를 하지 않는다(안 보이는 탭에서
 *    서버를 계속 두드리지 않는다).
 *  - 실행 중(status="running")인 동안에만 폴링을 이어가고, 끝나면 멈춘다.
 *  - running → 종료 전환을 실제로 목격했을 때만 onRunCompleted를 부른다 —
 *    재진입 시 이미 끝나 있던 상태까지 "방금 끝남"으로 다시 부르지 않는다.
 *  - 조회 실패는 LoadFailure로 보여준다(상태 3분법).
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ActiveRunSnapshot } from "./api";

const getRunRecord = vi.fn();
const getActiveRun = vi.fn();
const cancelActiveRun = vi.fn();

vi.mock("./api", () => ({
  getRunRecord: (...args: unknown[]) => getRunRecord(...args),
  getActiveRun: (...args: unknown[]) => getActiveRun(...args),
  cancelActiveRun: (...args: unknown[]) => cancelActiveRun(...args),
}));

const { LabView } = await import("./LabView");

const EMPTY: ActiveRunSnapshot = {
  job_id: null,
  workspace: null,
  status: null,
  started_at: null,
  finished_at: null,
  progress: null,
  error: null,
  result: null,
};

function running(overrides: Partial<ActiveRunSnapshot> = {}): ActiveRunSnapshot {
  return {
    ...EMPTY,
    job_id: "job-1",
    workspace: "ai/exp-1",
    status: "running",
    started_at: 100,
    progress: {
      tool: "run_backtest",
      workspace: "ai/exp-1",
      node_id: "bt",
      phase: "진행 중",
      phase_code: "node_progress",
      done: 1,
      total: 10,
      elapsed_sec: 1.0,
    },
    ...overrides,
  };
}

function done(overrides: Partial<ActiveRunSnapshot> = {}): ActiveRunSnapshot {
  return {
    ...EMPTY,
    job_id: "job-1",
    workspace: "ai/exp-1",
    status: "done",
    started_at: 100,
    finished_at: 200,
    result: { run_id: "r1", experiment_index: 5, in_sample_repeat: 1 },
    ...overrides,
  };
}

beforeEach(() => {
  getRunRecord.mockReset();
  getActiveRun.mockReset();
  cancelActiveRun.mockReset();
});

describe("연구실 — 실행 상태 폴링 on/off", () => {
  it("showActiveRun이 꺼져 있으면 GET /runs/active를 조회하지 않는다", async () => {
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} />);
    await new Promise((r) => setTimeout(r, 0));
    expect(getActiveRun).not.toHaveBeenCalled();
  });

  it("showActiveRun이 켜지면 즉시 한 번 조회한다", async () => {
    getActiveRun.mockResolvedValue(EMPTY);
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} showActiveRun />);
    await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(1));
  });
});

describe("연구실 — 실행 중에만 폴링을 이어간다", () => {
  it("running인 동안 계속 폴링하고, 종료되면 멈춘다", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      getActiveRun
        .mockResolvedValueOnce(running())
        .mockResolvedValueOnce(done())
        .mockResolvedValue(done()); // 더 불리면 안 되지만, 불려도 상태는 그대로

      render(<LabView runs={[]} runsStatus="ok" selectedRun={null} showActiveRun />);
      await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(1));

      await vi.advanceTimersByTimeAsync(2000);
      await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(2));

      // done 이후엔 재조회를 예약하지 않는다 — 더 기다려도 호출 수가 그대로다.
      await vi.advanceTimersByTimeAsync(10_000);
      expect(getActiveRun).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("running → done 전환을 목격하면 onRunCompleted를 한 번 부른다", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const finished = done();
      getActiveRun.mockResolvedValueOnce(running()).mockResolvedValueOnce(finished);
      const onRunCompleted = vi.fn();

      render(
        <LabView
          runs={[]}
          runsStatus="ok"
          selectedRun={null}
          showActiveRun
          onRunCompleted={onRunCompleted}
        />,
      );
      await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(1));
      await vi.advanceTimersByTimeAsync(2000);
      await waitFor(() => expect(onRunCompleted).toHaveBeenCalledTimes(1));
      expect(onRunCompleted).toHaveBeenCalledWith(finished);
    } finally {
      vi.useRealTimers();
    }
  });

  it("재진입 시 이미 끝나 있던 상태는 onRunCompleted를 부르지 않는다", async () => {
    getActiveRun.mockResolvedValue(done());
    const onRunCompleted = vi.fn();
    render(
      <LabView
        runs={[]}
        runsStatus="ok"
        selectedRun={null}
        showActiveRun
        onRunCompleted={onRunCompleted}
      />,
    );
    await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(onRunCompleted).not.toHaveBeenCalled();
  });
});

describe("연구실 — 이미 탭에 있는 채로 시작된 런 (리뷰 Important 회신)", () => {
  it("탭 전환 없이 backtest_started 후속 폴링이 진행 상태를 보여준다", async () => {
    // 재현 시나리오: 이미 연구실 탭을 보고 있고 아무것도 안 돈다(status:null).
    // 그 상태에서 채팅으로 backtest_started가 도착하면 App은 runCountThisSession을
    // 올릴 뿐 — 예전 코드는 effect deps가 showActiveRun뿐이라 이 카운터 변화에
    // 반응하지 않았고, 폴링은 첫 조회(null) 이후로 죽어 있어 진행바도 [취소]도
    // 다시 뜨지 않았다(탭을 나갔다 들어와야만 재조회됐다). 이 테스트는 탭 전환을
    // 전혀 하지 않고 runCountThisSession만 올려 재현한다 — 고치기 전엔 실패한다.
    getActiveRun.mockResolvedValueOnce(EMPTY).mockResolvedValueOnce(running());

    const { rerender } = render(
      <LabView
        runs={[]}
        runsStatus="ok"
        selectedRun={null}
        showActiveRun
        runCountThisSession={0}
      />,
    );
    await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(1));
    // 아직 아무것도 안 돈다 — [취소] 버튼이 없다.
    expect(screen.queryByRole("button", { name: /취소/ })).not.toBeInTheDocument();

    // backtest_started 도착 — App이 runCountThisSession을 올려 다시 내려준다
    // (탭은 그대로 "연구실"이다, showActiveRun은 안 바뀐다).
    rerender(
      <LabView
        runs={[]}
        runsStatus="ok"
        selectedRun={null}
        showActiveRun
        runCountThisSession={1}
      />,
    );

    await waitFor(() => expect(getActiveRun).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByRole("button", { name: /취소/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(/ai\/exp-1/)).toBeInTheDocument();
  });
});

describe("연구실 — 실행 상태 조회 실패", () => {
  it("조회 실패는 '없음'이 아니라 실패라고 말한다", async () => {
    getActiveRun.mockRejectedValue(new Error("HTTP 502"));
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} showActiveRun />);
    expect(await screen.findByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 502/)).toBeInTheDocument();
  });
});

describe("연구실 — 취소 버튼", () => {
  it("[취소]를 누르면 POST /runs/active/cancel을 호출한다", async () => {
    const user = userEvent.setup();
    getActiveRun.mockResolvedValue(running());
    cancelActiveRun.mockResolvedValue(true);
    render(<LabView runs={[]} runsStatus="ok" selectedRun={null} showActiveRun />);

    await user.click(await screen.findByRole("button", { name: /취소/ }));
    expect(cancelActiveRun).toHaveBeenCalledTimes(1);
  });
});
