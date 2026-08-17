/** 팝오버 위치 클램프 — 순수 기하 계산 (컴포넌트와 분리). */

// NodeSearchPopover.module.css의 --pop-width / --pop-list-max-height와 맞춘 값.
export const POPOVER_WIDTH = 280;
export const POPOVER_MAX_HEIGHT = 300;
export const VIEWPORT_MARGIN = 12;

/** 팝오버 좌상단을 뷰포트 안으로 당긴다 — 화면 오른쪽·아래 끝을 더블클릭해도
 *  280px 팝오버가 잘리지 않게. */
export function clampPopoverPosition(
  x: number,
  y: number,
  viewportWidth: number,
  viewportHeight: number,
): { left: number; top: number } {
  const maxLeft = viewportWidth - POPOVER_WIDTH - VIEWPORT_MARGIN;
  const maxTop = viewportHeight - POPOVER_MAX_HEIGHT - VIEWPORT_MARGIN;
  return {
    left: Math.max(VIEWPORT_MARGIN, Math.min(x, maxLeft)),
    top: Math.max(VIEWPORT_MARGIN, Math.min(y, maxTop)),
  };
}
