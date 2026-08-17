/** 좌/우 패널 폭·접힘 상태 — localStorage 영속 (순수 로직).
 *
 *  고정 4열 그리드(240/1fr/360/320)에서는 채팅 패널을 열면 크롬이 920px을
 *  먹어 1366px 화면의 캔버스가 ~446px밖에 안 남았다. 폭을 사용자가 정하고
 *  기억하게 한다 (.scratch/product-benchmark/issues/02 F항).
 */

export interface PanelLayout {
  libraryWidth: number;
  sidebarWidth: number;
  chatWidth: number;
  libraryCollapsed: boolean;
  sidebarCollapsed: boolean;
}

export const PANEL_MIN_WIDTH = 200;
export const PANEL_MAX_WIDTH = 560;
/** 접힘 상태에서 남는 스트립 폭 — 펼치기 버튼 자리. */
export const PANEL_COLLAPSED_WIDTH = 12;

export const PANEL_LAYOUT_STORAGE_KEY = "swing-trader.panelLayout";

export const DEFAULT_PANEL_LAYOUT: PanelLayout = {
  libraryWidth: 240,
  sidebarWidth: 360,
  chatWidth: 320,
  libraryCollapsed: false,
  sidebarCollapsed: false,
};

export function clampPanelWidth(width: number): number {
  if (!Number.isFinite(width)) {
    return width === Number.POSITIVE_INFINITY ? PANEL_MAX_WIDTH : PANEL_MIN_WIDTH;
  }
  return Math.min(PANEL_MAX_WIDTH, Math.max(PANEL_MIN_WIDTH, Math.round(width)));
}

/** 그리드 열에 실제로 들어갈 폭 — 접혀 있으면 스트립만. */
export function effectivePanelWidth(width: number, collapsed: boolean): number {
  return collapsed ? PANEL_COLLAPSED_WIDTH : width;
}

function readBoolean(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function readWidth(value: unknown, fallback: number): number {
  return typeof value === "number" ? clampPanelWidth(value) : fallback;
}

export function loadPanelLayout(): PanelLayout {
  try {
    const raw = localStorage.getItem(PANEL_LAYOUT_STORAGE_KEY);
    if (!raw) return DEFAULT_PANEL_LAYOUT;
    const parsed = JSON.parse(raw) as Partial<PanelLayout>;
    return {
      libraryWidth: readWidth(parsed.libraryWidth, DEFAULT_PANEL_LAYOUT.libraryWidth),
      sidebarWidth: readWidth(parsed.sidebarWidth, DEFAULT_PANEL_LAYOUT.sidebarWidth),
      chatWidth: readWidth(parsed.chatWidth, DEFAULT_PANEL_LAYOUT.chatWidth),
      libraryCollapsed: readBoolean(
        parsed.libraryCollapsed,
        DEFAULT_PANEL_LAYOUT.libraryCollapsed,
      ),
      sidebarCollapsed: readBoolean(
        parsed.sidebarCollapsed,
        DEFAULT_PANEL_LAYOUT.sidebarCollapsed,
      ),
    };
  } catch {
    localStorage.removeItem(PANEL_LAYOUT_STORAGE_KEY);
    return DEFAULT_PANEL_LAYOUT;
  }
}

export function persistPanelLayout(layout: PanelLayout): void {
  try {
    localStorage.setItem(PANEL_LAYOUT_STORAGE_KEY, JSON.stringify(layout));
  } catch {
    // 저장 실패(용량 등)는 조용히 무시 — 레이아웃은 부가 상태.
  }
}
