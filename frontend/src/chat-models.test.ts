import { describe, expect, it } from "vitest";

import {
  CHAT_MODEL_OPTIONS,
  chatModelOptions,
  DEFAULT_CHAT_MODEL_ID,
} from "./chat-models";

describe("chatModelOptions", () => {
  it("기본값(빈 문자열) 옵션이 맨 앞에 있다", () => {
    expect(CHAT_MODEL_OPTIONS[0].value).toBe("");
    expect(CHAT_MODEL_OPTIONS[0].label).toContain(DEFAULT_CHAT_MODEL_ID);
  });

  it("현재 값이 목록에 있으면 그대로 반환", () => {
    expect(chatModelOptions("claude-opus-4-8")).toBe(CHAT_MODEL_OPTIONS);
    expect(chatModelOptions("")).toBe(CHAT_MODEL_OPTIONS);
  });

  it("목록 밖 저장값은 맨 뒤 옵션으로 보존 — select가 값을 조용히 안 바꾼다", () => {
    const opts = chatModelOptions("claude-custom-x");
    expect(opts[opts.length - 1]).toEqual({
      value: "claude-custom-x",
      label: "직접 설정된 값 — claude-custom-x",
    });
    // 원본 목록은 불변
    expect(CHAT_MODEL_OPTIONS.some((o) => o.value === "claude-custom-x")).toBe(false);
  });

  it("모든 옵션 value는 유일하다", () => {
    const values = CHAT_MODEL_OPTIONS.map((o) => o.value);
    expect(new Set(values).size).toBe(values.length);
  });
});
