/** AI 패널 입력의 **여러 줄** 계약 (감사 F-6).
 *
 *  단축키 목록은 `Enter — AI 조수 메시지 전송 (Shift+Enter 줄바꿈)`이라고
 *  안내한다. 그런데 입력이 `<input>`이면 줄바꿈이 **물리적으로 불가능**해
 *  그 안내가 거짓말이었다. 안내를 지우지 않고 입력을 고친 이유는 여러 줄로
 *  묻는 수요(로그 붙여넣기·조건 나열)가 실제로 있기 때문이다.
 *
 *  그래서 여기서 고정하는 것:
 *  1. 입력은 `<textarea>`다 — 줄바꿈을 담을 수 있는 그릇
 *  2. Shift+Enter는 **전송하지 않는다** (줄바꿈 자리)
 *  3. Enter는 전송한다 — 그리고 여러 줄 텍스트가 **줄바꿈을 유지한 채** 나간다
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatEvent } from "./chat";

Element.prototype.scrollIntoView = function scrollIntoView() {};

const sent: string[] = [];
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
        verified: null,
        account: null,
        console_supported: true,
      }),
    getChatHistory: () => Promise.resolve([]),
    listConversations: () =>
      Promise.resolve({ active: null, conversations: [] }),
    connectChat: (onEvent: (e: ChatEvent) => void) => {
      captured.onEvent = onEvent;
      return {
        send: (text: string) => sent.push(text),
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
  sent.length = 0;
  captured.onEvent = undefined;
});

describe("ChatPanel 입력 — 안내대로 여러 줄이 된다", () => {
  it("입력은 textarea다 (줄바꿈을 담을 수 있는 그릇)", async () => {
    const input = renderPanel();
    await waitFor(() => expect(input).toHaveProperty("disabled", false));
    expect(input.tagName).toBe("TEXTAREA");
  });

  it("Shift+Enter는 전송하지 않는다 — 줄바꿈 자리다", async () => {
    const input = renderPanel();
    await waitFor(() => expect(input).toHaveProperty("disabled", false));

    await userEvent.click(input);
    await userEvent.keyboard("첫 줄{Shift>}{Enter}{/Shift}둘째 줄");

    expect(sent).toEqual([]); // 아직 전송 전
    expect((input as HTMLTextAreaElement).value).toBe("첫 줄\n둘째 줄");
  });

  it("Enter는 여러 줄을 줄바꿈째로 전송한다", async () => {
    const input = renderPanel();
    await waitFor(() => expect(input).toHaveProperty("disabled", false));

    await userEvent.click(input);
    await userEvent.keyboard("첫 줄{Shift>}{Enter}{/Shift}둘째 줄{Enter}");

    expect(sent).toEqual(["첫 줄\n둘째 줄"]);
    expect((input as HTMLTextAreaElement).value).toBe(""); // 전송 후 비워짐
  });
});
