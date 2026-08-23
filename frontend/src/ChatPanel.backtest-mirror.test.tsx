/** AI가 **이 스레드**에서 백테스트를 시작하면 연구실의 "이번 대화 실행
 *  횟수"가 따라간다 (Task 8 R2 계승 + Task C1/C2 갱신).
 *
 *  Task C1로 run_backtest가 턴 밖 배경 스레드로 옮겨가면서 채팅 액션은
 *  kind:"backtest_started"로 바뀌었고, 시작 시점엔 run_id가 없다(그건 완료
 *  후 GET /runs/active의 result.run_id에만 있다) — 그래서 콜백도
 *  onBacktestStarted({workspace})로 줄었다. 실제 결과 따라가기(선택·목록
 *  새로고침)는 이제 LabView의 ActiveRunPanel 폴링 몫이다.
 *
 *  다른 스레드에서 온 이벤트에 흔들리면 안 되므로 `mine` 게이트는 그대로 핀한다.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatEvent } from "./chat";

// jsdom에는 scrollIntoView가 없다 — 패널의 자동 스크롤 effect가 죽지 않게 shim.
Element.prototype.scrollIntoView = function scrollIntoView() {};

const captured: { onEvent?: (e: ChatEvent) => void } = {};

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () =>
      Promise.resolve({
        connected: true,
        detail: "로그인됨",
        token_saved: true,
        logged_in: true,
        verified: true,
        account: null,
        console_supported: true,
      }),
    getChatHistory: () => Promise.resolve([]),
    listConversations: () =>
      Promise.resolve({ active: null, conversations: [] }),
    createConversation: () => Promise.resolve({ id: "c1" }),
    selectConversation: () => Promise.resolve({ id: "c1" }),
    deleteConversation: () => Promise.resolve(),
    restoreSnapshot: () => Promise.resolve(true),
    connectChat: (onEvent: (e: ChatEvent) => void) => {
      captured.onEvent = onEvent;
      return {
        send: () => {},
        cancel: () => {},
        reconnectNow: () => {},
        close: () => {},
      };
    },
  };
});

const { ChatPanel } = await import("./ChatPanel");

function renderPanel(onBacktestStarted = vi.fn()) {
  render(
    <ChatPanel
      currentWorkspace="user/x"
      onOpenWorkspace={() => {}}
      onWorkspaceWritten={() => {}}
      onOpenSettings={() => {}}
      onBacktestStarted={onBacktestStarted}
    />,
  );
  return onBacktestStarted;
}

describe("ChatPanel — backtest_started → 연구실 실행 횟수 콜백", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
  });

  it("이 스레드의 backtest_started는 onBacktestStarted를 부른다", async () => {
    const onBacktestStarted = renderPanel();
    await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(captured.onEvent).toBeTruthy());

    captured.onEvent!({
      type: "action",
      workspace: "user/x",
      action: {
        kind: "backtest_started",
        workspace: "user/x",
        job_id: "job-1",
        status: "started",
      },
    });

    await waitFor(() =>
      expect(onBacktestStarted).toHaveBeenCalledWith({ workspace: "user/x" }),
    );
  });

  it("다른 스레드의 backtest_started에는 흔들리지 않는다", async () => {
    const onBacktestStarted = renderPanel();
    await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(captured.onEvent).toBeTruthy());

    captured.onEvent!({
      type: "action",
      workspace: "user/other",
      action: {
        kind: "backtest_started",
        workspace: "user/other",
        job_id: "job-9",
        status: "started",
      },
    });

    // 비동기 콜백이 없다는 것은 "아직 안 불렸다"가 아니라 "안 부른다"이므로
    // 한 틱 흘려보내고 확인한다.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(onBacktestStarted).not.toHaveBeenCalled();
  });
});
