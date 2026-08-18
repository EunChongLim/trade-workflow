/** 브라우저 저장소의 사용자 축 (이슈 14 E항).
 *
 *  여기가 지키는 문장: **같은 브라우저에서 계정을 바꿔도 이전 사용자의 작업
 *  데이터가 보이지 않는다.** 반대로 테마·패널 폭은 갈리지 않는다는 것도 함께
 *  못 박는다 — 과하게 가르면 계정을 바꿀 때마다 화면 설정을 다시 하게 된다.
 */

import { beforeEach, describe, expect, it } from "vitest";

import { loadDraftCanvas, persistDraftCanvas } from "./draft-canvas";
import { PANEL_LAYOUT_STORAGE_KEY } from "./panel-layout";
import { THEME_STORAGE_KEY } from "./theme";
import { slotKey } from "./trade-monitor-state";
import {
  clearScopedWebStorage,
  keyBelongsTo,
  scopedKey,
  scopedUser,
  setScopedUser,
} from "./user-scope";

const GRAPH = { nodes: [{ id: "a", type: "t", position: { x: 0, y: 0 }, data: {} }], edges: [] };

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  setScopedUser(null);
});

describe("scopedKey", () => {
  it("로그인 전에는 원래 키 그대로다", () => {
    expect(scopedKey("swing-trader.draftCanvas")).toBe("swing-trader.draftCanvas");
    expect(scopedUser()).toBeNull();
  });

  it("사용자마다 다른 키를 만든다", () => {
    setScopedUser("alice");
    const a = scopedKey("swing-trader.draftCanvas");
    setScopedUser("bob");
    expect(scopedKey("swing-trader.draftCanvas")).not.toBe(a);
  });

  it("keyBelongsTo는 접미가 정확히 일치할 때만 참", () => {
    setScopedUser("alice");
    const k = scopedKey("tradeMonitorState:draft");
    expect(keyBelongsTo(k, "alice")).toBe(true);
    expect(keyBelongsTo(k, "ali")).toBe(false);
    expect(keyBelongsTo(k, "bob")).toBe(false);
  });
});

describe("초안 캔버스", () => {
  it("사용자 A의 초안이 사용자 B에게 보이지 않는다", () => {
    setScopedUser("alice");
    persistDraftCanvas(GRAPH as never);
    expect(loadDraftCanvas()?.nodes).toHaveLength(1);

    setScopedUser("bob");
    expect(loadDraftCanvas()).toBeNull();

    setScopedUser("alice");
    expect(loadDraftCanvas()?.nodes).toHaveLength(1); // A 것은 그대로
  });
});

describe("Trade Monitor 슬롯", () => {
  it("캔버스 축 위에 사용자 축이 얹힌다", () => {
    setScopedUser("alice");
    const a = slotKey("user/ws1");
    setScopedUser("bob");
    const b = slotKey("user/ws1");
    expect(a).not.toBe(b);
    expect(a).toContain("tradeMonitorState:user/ws1");
    expect(b).toContain("tradeMonitorState:user/ws1");
  });
});

describe("로그아웃 정리", () => {
  it("떠나는 사용자의 작업 데이터를 지운다", () => {
    setScopedUser("alice");
    persistDraftCanvas(GRAPH as never);
    sessionStorage.setItem(scopedKey("swing-trader.runResult"), "{}");

    setScopedUser(null);
    clearScopedWebStorage("alice");

    setScopedUser("alice");
    expect(loadDraftCanvas()).toBeNull();
    expect(sessionStorage.getItem(scopedKey("swing-trader.runResult"))).toBeNull();
  });

  it("사용자 축이 없던 시절의 옛 키도 함께 치운다", () => {
    // 이슈 14 이전 앱이 남긴 키 — 남겨 두면 로그인 전에 읽히는 남의 초안이 된다.
    localStorage.setItem("swing-trader.draftCanvas", JSON.stringify(GRAPH));
    clearScopedWebStorage("alice");
    expect(localStorage.getItem("swing-trader.draftCanvas")).toBeNull();
  });

  it("테마·패널 폭은 건드리지 않는다 — 데이터가 아니라 브라우저 취향이다", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "dark");
    localStorage.setItem(PANEL_LAYOUT_STORAGE_KEY, "{}");
    clearScopedWebStorage("alice");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(localStorage.getItem(PANEL_LAYOUT_STORAGE_KEY)).toBe("{}");
  });

  it("다른 사용자의 키는 남긴다", () => {
    setScopedUser("bob");
    persistDraftCanvas(GRAPH as never);
    clearScopedWebStorage("alice");
    setScopedUser("bob");
    expect(loadDraftCanvas()?.nodes).toHaveLength(1);
  });
});
