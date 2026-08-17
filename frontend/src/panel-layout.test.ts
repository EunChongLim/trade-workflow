import { beforeEach, describe, expect, it } from "vitest";

import {
  DEFAULT_PANEL_LAYOUT,
  PANEL_COLLAPSED_WIDTH,
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  PANEL_LAYOUT_STORAGE_KEY,
  clampPanelWidth,
  effectivePanelWidth,
  loadPanelLayout,
  persistPanelLayout,
} from "./panel-layout";

beforeEach(() => {
  localStorage.clear();
});

describe("clampPanelWidth", () => {
  it("min/max 사이는 그대로", () => {
    expect(clampPanelWidth(300)).toBe(300);
  });

  it("min 아래는 min으로", () => {
    expect(clampPanelWidth(10)).toBe(PANEL_MIN_WIDTH);
  });

  it("max 위는 max로", () => {
    expect(clampPanelWidth(9999)).toBe(PANEL_MAX_WIDTH);
  });

  it("숫자가 아니면 min", () => {
    expect(clampPanelWidth(Number.NaN)).toBe(PANEL_MIN_WIDTH);
    expect(clampPanelWidth(Number.POSITIVE_INFINITY)).toBe(PANEL_MAX_WIDTH);
  });

  it("소수점은 정수로 반올림", () => {
    expect(clampPanelWidth(300.6)).toBe(301);
  });
});

describe("effectivePanelWidth", () => {
  it("접히면 12px 스트립만 남는다", () => {
    expect(effectivePanelWidth(400, true)).toBe(PANEL_COLLAPSED_WIDTH);
  });

  it("펼쳐져 있으면 폭 그대로", () => {
    expect(effectivePanelWidth(400, false)).toBe(400);
  });
});

describe("loadPanelLayout / persistPanelLayout", () => {
  it("저장된 값이 없으면 기본값", () => {
    expect(loadPanelLayout()).toEqual(DEFAULT_PANEL_LAYOUT);
  });

  it("저장 → 로드 왕복", () => {
    const layout = {
      ...DEFAULT_PANEL_LAYOUT,
      libraryWidth: 300,
      sidebarCollapsed: true,
    };
    persistPanelLayout(layout);
    expect(loadPanelLayout()).toEqual(layout);
  });

  it("깨진 JSON은 기본값으로 되돌리고 키를 지운다", () => {
    localStorage.setItem(PANEL_LAYOUT_STORAGE_KEY, "{not json");
    expect(loadPanelLayout()).toEqual(DEFAULT_PANEL_LAYOUT);
    expect(localStorage.getItem(PANEL_LAYOUT_STORAGE_KEY)).toBeNull();
  });

  it("일부 필드만 있으면 나머지는 기본값", () => {
    localStorage.setItem(
      PANEL_LAYOUT_STORAGE_KEY,
      JSON.stringify({ libraryWidth: 260 }),
    );
    expect(loadPanelLayout()).toEqual({
      ...DEFAULT_PANEL_LAYOUT,
      libraryWidth: 260,
    });
  });

  it("범위를 벗어난 저장값은 로드 시 clamp된다", () => {
    localStorage.setItem(
      PANEL_LAYOUT_STORAGE_KEY,
      JSON.stringify({ libraryWidth: 20, sidebarWidth: 5000 }),
    );
    const loaded = loadPanelLayout();
    expect(loaded.libraryWidth).toBe(PANEL_MIN_WIDTH);
    expect(loaded.sidebarWidth).toBe(PANEL_MAX_WIDTH);
  });

  it("접힘 플래그가 불리언이 아니면 기본값", () => {
    localStorage.setItem(
      PANEL_LAYOUT_STORAGE_KEY,
      JSON.stringify({ libraryCollapsed: "yes" }),
    );
    expect(loadPanelLayout().libraryCollapsed).toBe(false);
  });
});
