import { describe, expect, it } from "vitest";

import { parseChatEvent } from "./chat";

describe("parseChatEvent", () => {
  it("정상 이벤트를 통과시킨다", () => {
    expect(parseChatEvent(JSON.stringify({ type: "assistant_text", text: "hi" })))
      .toEqual({ type: "assistant_text", text: "hi" });
  });

  it("깨진 JSON은 error 이벤트로 강등", () => {
    expect(parseChatEvent("{oops").type).toBe("error");
  });

  it("모르는 type도 error로 강등", () => {
    expect(parseChatEvent(JSON.stringify({ type: "???" })).type).toBe("error");
  });

  it("done 이벤트 통과", () => {
    expect(parseChatEvent(JSON.stringify({ type: "done" }))).toEqual({ type: "done" });
  });

  it("error 이벤트 통과", () => {
    expect(parseChatEvent(JSON.stringify({ type: "error", message: "oops" })))
      .toEqual({ type: "error", message: "oops" });
  });

  it("action 이벤트 통과", () => {
    const action = { kind: "workspace_written", namespace: "claude", name: "h1" };
    expect(parseChatEvent(JSON.stringify({ type: "action", action })))
      .toEqual({ type: "action", action });
  });

  it("type 필드 없으면 error로 강등", () => {
    expect(parseChatEvent(JSON.stringify({ text: "no type" })).type).toBe("error");
  });
});
