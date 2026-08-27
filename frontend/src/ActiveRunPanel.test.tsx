/** ActiveRunPanel — GET /runs/active 스냅샷을 그대로 그리는 순수 표시 컴포넌트
 *  (Task C2, C1 리뷰 Critical 2건 회신).
 *
 *  여기서 고정하는 계약:
 *  - 실행 중이면 진행을 보여주고 [취소]가 `POST /runs/active/cancel`로
 *    직결된다(채팅 ⏹는 배경 스레드에 더 이상 안 닿는다).
 *  - 완료(done)에서 `in_sample_repeat >= 2`면 과최적화 경고가 다시 뜬다 —
 *    시작 시점 카드(backtest_started)는 이 값을 아예 모르기 때문에, 여기
 *    완료 지점이 유일한 등장 자리다. 1이면 안 뜬다.
 *  - 조회 자체가 실패하면 "실행 없음"이 아니라 LoadFailure를 보여준다
 *    (상태 3분법, 감사 F-5·F-12·F-13).
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ActiveRunPanel } from "./ActiveRunPanel";
import type { ActiveRunSnapshot } from "./api";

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

describe("ActiveRunPanel — 조회 3분법", () => {
  it("아직 조회한 적 없으면(unknown) 아무것도 그리지 않는다", () => {
    const { container } = render(
      <ActiveRunPanel
        status="unknown"
        snapshot={null}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("조회 실패는 '없음'이 아니라 LoadFailure를 보여준다", () => {
    render(
      <ActiveRunPanel
        status="error"
        error="HTTP 502"
        snapshot={null}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 502/)).toBeInTheDocument();
  });

  it("한 번도 안 돈 적 있으면(status=null) 조용히 빈다", () => {
    const { container } = render(
      <ActiveRunPanel status="ok" snapshot={EMPTY} onCancel={() => Promise.resolve()} onDismiss={() => Promise.resolve()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("ActiveRunPanel — 실행 중", () => {
  it("워크스페이스·진행을 보여주고 [취소] 버튼이 취소 콜백을 부른다", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn(() => Promise.resolve());
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{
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
            done: 3,
            total: 10,
            elapsed_sec: 4.2,
          },
        }}
        onCancel={onCancel}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/ai\/exp-1/)).toBeInTheDocument();
    expect(screen.getByText(/3\/10/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /취소/ }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

describe("ActiveRunPanel — 진행도 시각화 (이슈 06)", () => {
  const RUNNING_WITH_PROGRESS: ActiveRunSnapshot = {
    ...EMPTY,
    job_id: "job-1",
    workspace: "ai/exp-1",
    status: "running",
    started_at: 100,
    progress: {
      tool: "run_backtest",
      workspace: "ai/exp-1",
      node_id: "news_score",
      phase: "진행 중",
      phase_code: "node_progress",
      done: 3,
      total: 10,
      elapsed_sec: 4.2,
    },
  };

  it("지금 처리 중인 노드(node_id)를 보여준다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={RUNNING_WITH_PROGRESS}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/news_score 노드 처리 중/)).toBeInTheDocument();
  });

  it("done/total이 있으면 진행 바(progressbar)를 그린다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={RUNNING_WITH_PROGRESS}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar).toHaveAttribute("aria-valuemax", "10");
  });

  it("done/total이 없으면(파이프라인 시작 직후) 진행 바 없이 텍스트만 보여준다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{
          ...RUNNING_WITH_PROGRESS,
          progress: {
            ...RUNNING_WITH_PROGRESS.progress!,
            node_id: null,
            done: null,
            total: null,
          },
        }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.queryByText(/노드 처리 중/)).not.toBeInTheDocument();
  });
});

describe("ActiveRunPanel — 완료 시 과최적화 경고 (C1 리뷰 Critical)", () => {
  it("in_sample_repeat >= 2면 경고를 보여준다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{
          ...EMPTY,
          job_id: "job-1",
          workspace: "ai/exp-1",
          status: "done",
          started_at: 100,
          finished_at: 200,
          result: { run_id: "r1", experiment_index: 4, in_sample_repeat: 2 },
        }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/같은 구간 2회째/)).toBeInTheDocument();
    expect(screen.getByText(/과최적화/)).toBeInTheDocument();
  });

  it("in_sample_repeat === 1이면 경고가 없다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{
          ...EMPTY,
          job_id: "job-1",
          workspace: "ai/exp-1",
          status: "done",
          started_at: 100,
          finished_at: 200,
          result: { run_id: "r1", experiment_index: 4, in_sample_repeat: 1 },
        }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.queryByText(/과최적화/)).not.toBeInTheDocument();
  });
});

describe("ActiveRunPanel — 폴링 실패해도 running이면 [취소]가 살아있다 (리뷰 Important 2)", () => {
  it("status=error인데 마지막 스냅샷이 running이면 진행 막대·[취소]와 에러를 함께 보여준다", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn(() => Promise.resolve());
    render(
      <ActiveRunPanel
        status="error"
        error="HTTP 502"
        snapshot={{
          ...EMPTY,
          job_id: "job-1",
          workspace: "ai/exp-1",
          status: "running",
          started_at: 100,
        }}
        onCancel={onCancel}
        onDismiss={() => Promise.resolve()}
      />,
    );
    // 실패를 숨기지 않는다.
    expect(screen.getByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP 502/)).toBeInTheDocument();
    // 그런데도 진행 막대와 [취소]는 그대로 있다 — 54분짜리 런의 유일한 정지 수단.
    expect(screen.getByText(/ai\/exp-1/)).toBeInTheDocument();
    const cancelButton = screen.getByRole("button", { name: /취소/ });
    await user.click(cancelButton);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("status=error인데 스냅샷이 없거나 running이 아니면 실패만 보여준다(기존 계약 유지)", () => {
    render(
      <ActiveRunPanel status="error" error="HTTP 502" snapshot={null} onCancel={() => Promise.resolve()} onDismiss={() => Promise.resolve()} />,
    );
    expect(screen.getByText(/없다는 뜻이 아닙니다/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /취소/ })).not.toBeInTheDocument();
  });
});

describe("ActiveRunPanel — 종료 스냅샷 닫기 ✕ (실행현황 UI 스펙)", () => {
  const ERROR_SNAP: ActiveRunSnapshot = {
    ...EMPTY,
    job_id: "job-1",
    workspace: "ai/exp-1",
    status: "error",
    error: "NAVER 401",
  };

  it("done·error·cancelled 바에 ✕(닫기)가 있고 클릭하면 onDismiss를 부른다", async () => {
    const user = userEvent.setup();
    for (const status of ["done", "error", "cancelled"] as const) {
      const onDismiss = vi.fn(() => Promise.resolve());
      const { unmount } = render(
        <ActiveRunPanel
          status="ok"
          snapshot={{
            ...ERROR_SNAP,
            status,
            result:
              status === "done"
                ? { run_id: "r1", experiment_index: 1, in_sample_repeat: 1 }
                : null,
          }}
          onCancel={() => Promise.resolve()}
          onDismiss={onDismiss}
        />,
      );
      await user.click(screen.getByRole("button", { name: "닫기" }));
      expect(onDismiss).toHaveBeenCalledTimes(1);
      unmount();
    }
  });

  it("acknowledged된 종료 스냅샷은 아무것도 그리지 않는다", () => {
    const { container } = render(
      <ActiveRunPanel
        status="ok"
        snapshot={{ ...ERROR_SNAP, acknowledged: true }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("running 바에는 ✕가 없다 — 그 자리는 [취소]뿐(오클릭 금지)", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{ ...ERROR_SNAP, status: "running", error: null }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.queryByRole("button", { name: "닫기" })).toBeNull();
    expect(screen.getByRole("button", { name: /취소/ })).toBeInTheDocument();
  });

  it("running 바는 승격 스타일(.running 클래스)을 가진다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{ ...ERROR_SNAP, status: "running", error: null }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByRole("status", { name: "백테스트 진행" }).className).toMatch(
      /running/,
    );
  });
});

describe("ActiveRunPanel — 오류·취소 종료", () => {
  it("error 상태는 실패를 보여준다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{
          ...EMPTY,
          job_id: "job-1",
          workspace: "ai/exp-1",
          status: "error",
          error: "스펙이 백테스트가 아니다",
        }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/백테스트 실패/)).toBeInTheDocument();
    expect(screen.getByText(/스펙이 백테스트가 아니다/)).toBeInTheDocument();
  });

  it("cancelled 상태는 취소했음을 보여준다", () => {
    render(
      <ActiveRunPanel
        status="ok"
        snapshot={{ ...EMPTY, job_id: "job-1", workspace: "ai/exp-1", status: "cancelled" }}
        onCancel={() => Promise.resolve()}
        onDismiss={() => Promise.resolve()}
      />,
    );
    expect(screen.getByText(/취소했습니다/)).toBeInTheDocument();
  });
});
