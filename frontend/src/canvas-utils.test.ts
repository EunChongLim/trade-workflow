import { describe, expect, it } from "vitest";

import { nextNodeId } from "./canvas-utils";

describe("nextNodeId", () => {
  // ID 충돌 실결함 수리 (.scratch/streamsets-ux/issues/02):
  // 모듈 전역 카운터는 페이지 로드마다 0에서 시작해, draft/워크스페이스 복원
  // 캔버스에 같은 타입 노드를 추가하면 기존 ID와 충돌했다.
  it("starts at 1 on an empty canvas", () => {
    expect(nextNodeId("trend_filter", [])).toBe("trend_filter-1");
  });

  it("continues past ids restored from draft/workspace", () => {
    expect(nextNodeId("trend_filter", ["trend_filter-2"])).toBe(
      "trend_filter-3",
    );
    expect(nextNodeId("trend_filter", ["trend_filter-1", "trend_filter-7"])).toBe(
      "trend_filter-8",
    );
  });

  it("ignores other types and non-numeric suffixes", () => {
    expect(nextNodeId("box", ["box-abc", "trend-9", "box-1"])).toBe("box-2");
  });

  it("does not confuse types sharing a prefix", () => {
    // "box_breakout-5"는 "box" 타입의 suffix가 아니다
    expect(nextNodeId("box", ["box_breakout-5"])).toBe("box-1");
  });
});
