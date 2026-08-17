/** 테마 해석 + JS에서 쓸 색의 단일 출처 (.scratch/product-benchmark/issues/05 B).
 *
 *  색 리터럴이 허용되는 파일은 ``tokens.css``와 **이 파일뿐이다**
 *  (회귀 고정: no-hardcoded-colors.test.ts). 이 파일의 리터럴은 전부
 *  ``getComputedStyle``이 빈 값을 줄 때의 **폴백**이다 — jsdom처럼
 *  스타일시트가 없는 환경에서 차트가 죽지 않게 하는 용도.
 *
 *  구조
 *  ────
 *  - 순수 함수(``parseThemePref`` / ``resolveTheme`` / ``themeAttr`` …):
 *    저장소·DOM을 인자로만 받는다. vitest가 이 함수들만 검증한다.
 *  - 모듈 스토어(``setThemePref`` / ``subscribeTheme``): 실제 앱 상태.
 *    ``useSyncExternalStore``로 컴포넌트가 구독한다.
 *  - 토큰 읽기(``readToken`` / ``readChartTokens``): CSS 변수를 실제 색 문자열로.
 *    lightweight-charts·미니맵처럼 CSS 클래스를 못 쓰는 자리에서만 쓴다.
 */

import { useSyncExternalStore } from "react";

export type ThemePref = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_PREFS: readonly ThemePref[] = ["light", "dark", "system"];
export const THEME_STORAGE_KEY = "swing-trader.theme";
export const DARK_MEDIA_QUERY = "(prefers-color-scheme: dark)";

export const THEME_PREF_LABEL: Record<ThemePref, string> = {
  light: "라이트",
  dark: "다크",
  system: "시스템 설정 따름",
};

/** localStorage만 있으면 되는 최소 인터페이스 — 테스트가 가짜를 넣기 쉽게. */
export interface ThemeStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

// ── 순수 함수 ──────────────────────────────────────────────────────────────

export function isThemePref(value: unknown): value is ThemePref {
  return typeof value === "string" && (THEME_PREFS as readonly string[]).includes(value);
}

/** 저장된 문자열 → 선호. 모르는 값·null은 전부 "system"으로 떨어뜨린다. */
export function parseThemePref(raw: string | null | undefined): ThemePref {
  return isThemePref(raw) ? raw : "system";
}

/** 선호 + 시스템 상태 → 실제로 칠할 테마. */
export function resolveTheme(pref: ThemePref, systemPrefersDark: boolean): ResolvedTheme {
  if (pref === "system") return systemPrefersDark ? "dark" : "light";
  return pref;
}

/** ``<html data-theme>``에 찍을 값. "system"은 **속성을 지우는 것**이 맞다
 *  — 그래야 tokens.css의 prefers-color-scheme 미디어쿼리가 다시 살아난다. */
export function themeAttr(pref: ThemePref): ResolvedTheme | null {
  return pref === "system" ? null : pref;
}

export function readThemePref(storage: ThemeStorage | null | undefined): ThemePref {
  if (!storage) return "system";
  try {
    return parseThemePref(storage.getItem(THEME_STORAGE_KEY));
  } catch {
    // 사파리 프라이빗 모드 등에서 getItem이 던질 수 있다.
    return "system";
  }
}

export function writeThemePref(
  storage: ThemeStorage | null | undefined,
  pref: ThemePref,
): void {
  if (!storage) return;
  try {
    storage.setItem(THEME_STORAGE_KEY, pref);
  } catch {
    // 저장 실패는 무시 — 이번 세션 동안만 적용된다.
  }
}

/** 루트 엘리먼트에 data-theme를 찍거나(명시) 지운다(시스템). */
export function applyThemeAttr(root: Element | null | undefined, pref: ThemePref): void {
  if (!root) return;
  const attr = themeAttr(pref);
  if (attr === null) root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", attr);
}

// ── 모듈 스토어 ────────────────────────────────────────────────────────────

function browserStorage(): ThemeStorage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

function darkMedia(): MediaQueryList | null {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return null;
  return window.matchMedia(DARK_MEDIA_QUERY);
}

export function systemPrefersDark(): boolean {
  return darkMedia()?.matches ?? false;
}

let pref: ThemePref = readThemePref(browserStorage());
const listeners = new Set<() => void>();

function notify(): void {
  for (const fn of listeners) fn();
}

export function getThemePref(): ThemePref {
  return pref;
}

export function getResolvedTheme(): ResolvedTheme {
  return resolveTheme(pref, systemPrefersDark());
}

export function setThemePref(next: ThemePref): void {
  pref = next;
  writeThemePref(browserStorage(), next);
  applyThemeAttr(typeof document === "undefined" ? null : document.documentElement, next);
  notify();
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** 앱 부팅 시 1회 — 저장된 선호를 DOM에 찍고 시스템 변화를 구독한다. */
export function initTheme(): void {
  pref = readThemePref(browserStorage());
  applyThemeAttr(typeof document === "undefined" ? null : document.documentElement, pref);
  darkMedia()?.addEventListener("change", () => {
    // 시스템을 따르는 동안에만 화면이 바뀐다 — 구독자에게만 알리면 된다.
    if (pref === "system") notify();
  });
}

export function useThemePref(): ThemePref {
  return useSyncExternalStore(subscribeTheme, getThemePref, getThemePref);
}

/** 차트·미니맵처럼 "지금 무슨 테마냐"로 다시 그려야 하는 곳에서 쓴다. */
export function useResolvedTheme(): ResolvedTheme {
  return useSyncExternalStore(subscribeTheme, getResolvedTheme, () => "light" as const);
}

// ── 토큰 읽기 ──────────────────────────────────────────────────────────────

/** 토큰을 못 읽었을 때 쓸 중립 회색. 빈 문자열을 넘기면 SVG fill이 조용히
 *  무효값이 되어 도형이 사라진다 — "폴백은 죽지 않게"가 이 파일의 원칙이다. */
export const FALLBACK_NEUTRAL = "#8e8e93";

/** CSS 변수 → 실제 색 문자열. 스타일시트가 없으면 fallback.
 *  ``name``은 ``--`` 접두를 포함한 토큰 이름. */
export function readToken(name: string, fallback: string): string {
  if (typeof window === "undefined" || typeof document === "undefined") return fallback;
  const root = document.documentElement;
  if (!root) return fallback;
  const value = window.getComputedStyle(root).getPropertyValue(name).trim();
  return value === "" ? fallback : value;
}

export interface ChartTokens {
  background: string;
  text: string;
  grid: string;
  border: string;
  up: string;
  down: string;
  benchmark: string;
  equity: string;
  drawdownLine: string;
  drawdownTop: string;
  drawdownBottom: string;
  volumeUp: string;
  volumeDown: string;
  movingAverages: string[];
}

/** lightweight-charts 옵션에 넣을 색 묶음 — 테마가 바뀌면 다시 읽어 applyOptions. */
export function readChartTokens(): ChartTokens {
  return {
    background: readToken("--chart-bg", "#ffffff"),
    text: readToken("--chart-text", "#1a1a1a"),
    grid: readToken("--chart-grid", "#f0f0f2"),
    border: readToken("--chart-border", "#e5e5e7"),
    up: readToken("--up", "#d32f2f"),
    down: readToken("--down", "#1976d2"),
    benchmark: readToken("--chart-benchmark", "#9e9e9e"),
    equity: readToken("--chart-equity", "#2e7d32"),
    drawdownLine: readToken("--chart-dd-line", "#d32f2f"),
    drawdownTop: readToken("--chart-dd-top", "rgba(211, 47, 47, 0.3)"),
    drawdownBottom: readToken("--chart-dd-bottom", "rgba(211, 47, 47, 0.05)"),
    volumeUp: readToken("--chart-vol-up", "rgba(211, 47, 47, 0.267)"),
    volumeDown: readToken("--chart-vol-down", "rgba(25, 118, 210, 0.267)"),
    movingAverages: [
      readToken("--ma-1", "#2962ff"),
      readToken("--ma-2", "#ff6d00"),
      readToken("--ma-3", "#9c27b0"),
      readToken("--ma-4", "#00897b"),
      readToken("--ma-5", "#c2185b"),
    ],
  };
}
