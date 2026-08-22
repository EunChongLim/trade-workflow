/** AI가 **이 스레드**에서 백테스트를 돌리면 연구실 거울(선택 런·실행 횟수)이
 *  따라간다 (Task 8, R2 — 연구실·캔버스는 같은 캔버스 키 스레드를 공유한다).
 *  다른 스레드에서 온 이벤트에 거울이 흔들리면 안 되므로 `mine` 게이트를 핀한다.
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

function renderPanel(onBacktestRan = vi.fn()) {
  render(
    <ChatPanel
      currentWorkspace="user/x"
      onOpenWorkspace={() => {}}
      onWorkspaceWritten={() => {}}
      onOpenSettings={() => {}}
      onBacktestRan={onBacktestRan}
    />,
  );
  return onBacktestRan;
}

describe("ChatPanel — backtest_ran → 연구실 거울 콜백", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
  });

  it("이 스레드의 backtest_ran은 onBacktestRan을 부른다", async () => {
    const onBacktestRan = renderPanel();
    await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(captured.onEvent).toBeTruthy());

    captured.onEvent!({
      type: "action",
      workspace: "user/x",
      action: {
        kind: "backtest_ran",
        workspace: "user/x",
        run_id: "r1",
        experiment_index: 3,
        in_sample_repeat: 1,
      },
    });

    await waitFor(() =>
      expect(onBacktestRan).toHaveBeenCalledWith({
        workspace: "user/x",
        runId: "r1",
        experimentIndex: 3,
        inSampleRepeat: 1,
      }),
    );
  });

  it("다른 스레드의 backtest_ran에는 흔들리지 않는다", async () => {
    const onBacktestRan = renderPanel();
    await screen.findByPlaceholderText(/메시지를 입력하세요/);
    await waitFor(() => expect(captured.onEvent).toBeTruthy());

    captured.onEvent!({
      type: "action",
      workspace: "user/other",
      action: {
        kind: "backtest_ran",
        workspace: "user/other",
        run_id: "r9",
        experiment_index: 1,
        in_sample_repeat: 1,
      },
    });

    // 비동기 콜백이 없다는 것은 "아직 안 불렸다"가 아니라 "안 부른다"이므로
    // 한 틱 흘려보내고 확인한다.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(onBacktestRan).not.toHaveBeenCalled();
  });
});
