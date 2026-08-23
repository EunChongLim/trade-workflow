/** 백테스트 실행 행동 카드 — Task C1/C2 이후 계약: run_backtest는 턴 밖
 *  배경 스레드로 넘어가고, 채팅 액션은 kind:"backtest_started"
 *  {job_id, workspace, status:"started"}로 **시작**만 알린다 — 결과(실험
 *  번호·과최적화 경고)는 더 이상 여기 없다(GET /runs/active 폴링, 즉
 *  ActiveRunPanel.tsx 몫).
 *
 *  C1 리뷰 Critical: kind가 "backtest_ran"에서 바뀌면서 renderAction이
 *  아는 게 없어 `return null` — AI가 백테스트를 돌려도 채팅에 **아무것도**
 *  안 뜨는 회귀였다. 여기서 고정하는 것은 "backtest_started가 뭔가를
 *  렌더한다"이다(null이 아니다).
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ActionCard } from "./ChatPanel";

describe("백테스트 시작 카드", () => {
  it("backtest_started는 null이 아니라 카드를 렌더한다 (C1 리뷰 Critical)", () => {
    const { container } = render(
      <ActionCard
        action={{
          kind: "backtest_started",
          workspace: "ai/exp-1",
          job_id: "job-1",
          status: "started",
        }}
      />,
    );
    expect(container).not.toBeEmptyDOMElement();
  });

  it("실행 중인 캔버스를 보여준다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_started",
          workspace: "ai/exp-1",
          job_id: "job-1",
          status: "started",
        }}
      />,
    );
    expect(screen.getByText(/ai\/exp-1/)).toBeInTheDocument();
  });

  it("결과가 아니라 시작임을 말한다 — 결과 수치를 지어내지 않는다", () => {
    render(
      <ActionCard
        action={{
          kind: "backtest_started",
          workspace: "ai/exp-1",
          job_id: "job-1",
          status: "started",
        }}
      />,
    );
    expect(screen.getByText(/시작했습니다/)).toBeInTheDocument();
    expect(screen.queryByText(/번째 실험/)).not.toBeInTheDocument();
    expect(screen.queryByText(/과최적화/)).not.toBeInTheDocument();
  });
});
