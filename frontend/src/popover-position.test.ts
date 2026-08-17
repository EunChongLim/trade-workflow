import { describe, expect, it } from "vitest";

import { clampPopoverPosition } from "./popover-position";

describe("clampPopoverPosition", () => {
  const W = 1280;
  const H = 800;

  it("화면 가운데 더블클릭은 그 자리 그대로", () => {
    expect(clampPopoverPosition(400, 300, W, H)).toEqual({ left: 400, top: 300 });
  });

  it("오른쪽 끝 더블클릭은 팝오버 폭만큼 왼쪽으로 당긴다", () => {
    const { left } = clampPopoverPosition(W - 5, 300, W, H);
    expect(left).toBe(W - 280 - 12);
    expect(left + 280).toBeLessThanOrEqual(W);
  });

  it("아래쪽 끝 더블클릭은 위로 당긴다", () => {
    const { top } = clampPopoverPosition(400, H - 5, W, H);
    expect(top).toBe(H - 300 - 12);
  });

  it("왼쪽·위 여백보다 안쪽으로는 들어가지 않는다", () => {
    expect(clampPopoverPosition(0, 0, W, H)).toEqual({ left: 12, top: 12 });
  });

  it("팝오버보다 좁은 화면에서도 왼쪽 여백을 지킨다", () => {
    expect(clampPopoverPosition(100, 100, 200, 200).left).toBe(12);
  });
});
