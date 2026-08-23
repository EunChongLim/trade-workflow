/** tool_progress 이벤트는 턴을 끝내지 않는다 (fix round 1 Critical).
 *
 *  chat.ts의 VALID_EVENT_TYPES에 tool_progress가 없으면 parseChatEvent가
 *  이걸 error로 강등하고, ChatPanel은 error를 턴 종료로 취급한다
 *  (setBusyThread(null) + ⚠️ 스티키). 결과: 블로킹 중인 run_backtest가
 *  진행을 보고하는 순간 스피너가 죽고, 이후 도착하는 진짜 tool_progress
 *  마다 경고가 하나씩 쌓인다 — 고치기 전(그냥 조용함)보다 나쁜 상태다.
 *
 *  아직 진행 UI는 없다(다음 작업 몫) — 여기서 고정하는 계약은 딱 하나,
 *  "모르는 채로도 무해하게 무시된다"이다.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatEvent } from "./chat";

Element.prototype.scrollIntoView = function scrollIntoView() {};

const captured: { onEvent?: (e: ChatEvent) => void } = {};
const sendSpy = vi.fn();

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
        send: sendSpy,
        cancel: () => {},
        reconnectNow: () => {},
        close: () => {},
      };
    },
  };
});

const { ChatPanel } = await import("./ChatPanel");

function renderPanel() {
  render(
    <ChatPanel
      onOpenWorkspace={() => {}}
      onWorkspaceWritten={() => {}}
      onOpenSettings={() => {}}
    />,
  );
  return screen.getByLabelText("메시지 입력");
}

beforeEach(() => {
  captured.onEvent = undefined;
  sendSpy.mockClear();
});

describe("ChatPanel — tool_progress는 턴을 끝내지 않는다", () => {
  it("진행 중 tool_progress가 와도 스피너가 살아있고 경고가 안 뜬다", async () => {
    const input = renderPanel();
    await waitFor(() => expect(input).toHaveProperty("disabled", false));

    await userEvent.click(input);
    await userEvent.keyboard("4년치 백테스트 돌려줘{Enter}");
    await waitFor(() => expect(sendSpy).toHaveBeenCalledTimes(1));

    // 턴 시작 — "생각 중…" 스피너가 뜬다.
    expect(await screen.findByText(/생각 중…/)).toBeInTheDocument();

    // 블로킹 중인 run_backtest가 진행을 보고한다 — 이게 error로 강등되면
    // 여기서 스피너가 죽고 ⚠️가 뜬다(리뷰가 지적한 바로 그 회귀).
    captured.onEvent?.({
      type: "tool_progress",
      progress: {
        tool: "run_backtest", workspace: "draft", node_id: "bt",
        phase: "진행 중", phase_code: "node_progress", done: 1, total: 1000,
        elapsed_sec: 2.0,
      },
    } as ChatEvent);

    // 턴이 안 끝났다 — 스피너 여전히 살아있고 경고 없음.
    expect(screen.getByText(/생각 중…/)).toBeInTheDocument();
    expect(screen.queryByText(/⚠️/)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/알 수 없는 이벤트 타입/),
    ).not.toBeInTheDocument();

    // 여러 개가 연달아 와도(4년 백테스트의 실제 패턴) 여전히 무해하다.
    for (let i = 0; i < 3; i += 1) {
      captured.onEvent?.({
        type: "tool_progress",
        progress: {
          tool: "run_backtest", workspace: "draft", node_id: "bt",
          phase: "진행 중", phase_code: "node_progress", done: i + 2,
          total: 1000, elapsed_sec: 2.0 + i,
        },
      } as ChatEvent);
    }
    expect(screen.getByText(/생각 중…/)).toBeInTheDocument();
    expect(screen.queryByText(/⚠️/)).not.toBeInTheDocument();

    // 실제 턴 종료(done)는 정상적으로 스피너를 끈다 — tool_progress가
    // "턴을 못 끝내게 막은 것"이 아니라 "끝을 앞당기지 않았을 뿐"임을 함께 확인.
    captured.onEvent?.({ type: "done" } as ChatEvent);
    await waitFor(() => expect(screen.queryByText(/생각 중…/)).not.toBeInTheDocument());
  });
});
