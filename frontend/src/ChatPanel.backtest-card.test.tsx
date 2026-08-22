/** 백테스트 실행 행동 카드 — AI가 스스로 돌린 실험 번호 + 과최적화 경고
 *  (.superpowers/sdd/2026-08-22-ai-lab task 7). 백엔드 action 계약(Task 4):
 *  {kind: "backtest_ran", workspace, run_id, experiment_index, in_sample_repeat}.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ActionCard } from "./ChatPanel";

describe("백테스트 실행 카드", () => {
  it("실행한 캔버스와 실험 번호를 보여준다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_ran",
          workspace: "ai/exp-1",
          run_id: "r1",
          experiment_index: 3,
          in_sample_repeat: 1,
        }}
      />,
    );
    expect(screen.getByText(/ai\/exp-1/)).toBeInTheDocument();
    expect(screen.getByText(/3번째 실험/)).toBeInTheDocument();
  });

  it("같은 구간 반복이면 과최적화 경고를 띄운다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_ran",
          workspace: "ai/exp-1",
          run_id: "r2",
          experiment_index: 4,
          in_sample_repeat: 3,
        }}
      />,
    );
    expect(screen.getByText(/같은 구간 3회째/)).toBeInTheDocument();
  });

  it("경계값 — 같은 구간 2회째부터 경고가 뜬다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_ran",
          workspace: "ai/exp-1",
          run_id: "r2",
          experiment_index: 2,
          in_sample_repeat: 2,
        }}
      />,
    );
    expect(screen.getByText(/같은 구간 2회째/)).toBeInTheDocument();
  });

  it("첫 실행에는 경고를 띄우지 않는다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_ran",
          workspace: "ai/exp-1",
          run_id: "r1",
          experiment_index: 1,
          in_sample_repeat: 1,
        }}
      />,
    );
    expect(screen.queryByText(/과최적화/)).not.toBeInTheDocument();
  });
});
