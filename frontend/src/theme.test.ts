import { describe, expect, it } from "vitest";

import {
  THEME_PREFS,
  THEME_PREF_LABEL,
  THEME_STORAGE_KEY,
  applyThemeAttr,
  isThemePref,
  parseThemePref,
  readThemePref,
  resolveTheme,
  themeAttr,
  writeThemePref,
  type ThemePref,
} from "./theme";

/** localStorage 대역 — 던지는 저장소(사파리 프라이빗 모드)도 흉내 낼 수 있게. */
function fakeStorage(initial: Record<string, string> = {}, throws = false) {
  const data = new Map(Object.entries(initial));
  return {
    data,
    getItem(key: string) {
      if (throws) throw new Error("denied");
      return data.get(key) ?? null;
    },
    setItem(key: string, value: string) {
      if (throws) throw new Error("denied");
      data.set(key, value);
    },
  };
}

describe("테마 선호 파싱", () => {
  // THEME_PREFS를 리터럴로 되받아 적는 건 상수 재기술이라 아무것도 못 잡는다
  // (isThemePref도 THEME_PREFS로 구현돼 순환이다). 대신 **선호가 하나 늘었을 때
  // 실제로 깨질 배선**을 잰다 — 라벨 누락과 해석 누락.
  it("모든 선호에 UI 라벨이 있다 (없으면 셀렉트에 빈 항목이 뜬다)", () => {
    for (const p of THEME_PREFS) {
      expect(THEME_PREF_LABEL[p], `${p} 라벨 없음`).toBeTruthy();
    }
    expect(new Set(Object.values(THEME_PREF_LABEL)).size).toBe(THEME_PREFS.length);
  });

  it("모든 선호가 시스템 상태와 무관하게 light/dark 중 하나로 해석된다", () => {
    for (const p of THEME_PREFS) {
      for (const systemDark of [true, false]) {
        expect(["light", "dark"], `${p}/${systemDark}`).toContain(
          resolveTheme(p, systemDark),
        );
      }
    }
  });

  it("선호가 아닌 값은 거른다", () => {
    for (const bad of ["Dark", "auto", "", null, undefined, 0, {}, []]) {
      expect(isThemePref(bad), String(bad)).toBe(false);
    }
  });

  it("모르는 값·null·빈 문자열은 전부 system으로 떨어진다", () => {
    for (const raw of [null, undefined, "", "Dark", "auto", "{}"]) {
      expect(parseThemePref(raw)).toBe("system");
    }
  });

  it("저장된 유효 값은 그대로 살아난다", () => {
    expect(parseThemePref("dark")).toBe("dark");
    expect(parseThemePref("light")).toBe("light");
  });
});

describe("system → 실제 테마 해석", () => {
  const cases: [ThemePref, boolean, string][] = [
    ["light", true, "light"],
    ["light", false, "light"],
    ["dark", false, "dark"],
    ["dark", true, "dark"],
    ["system", true, "dark"],
    ["system", false, "light"],
  ];
  it.each(cases)("pref=%s, systemDark=%s → %s", (pref, systemDark, want) => {
    expect(resolveTheme(pref, systemDark)).toBe(want);
  });

  it("명시 선택은 시스템 상태를 무시한다 — 이게 3택 셀렉트의 존재 이유", () => {
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
});

describe("data-theme 속성", () => {
  it("system은 속성을 **지운다** — 그래야 미디어쿼리가 다시 산다", () => {
    expect(themeAttr("system")).toBeNull();
    expect(themeAttr("light")).toBe("light");
    expect(themeAttr("dark")).toBe("dark");
  });

  it("applyThemeAttr가 루트에 찍고, system이면 지운다", () => {
    const root = document.createElement("html");
    applyThemeAttr(root, "dark");
    expect(root.getAttribute("data-theme")).toBe("dark");
    applyThemeAttr(root, "light");
    expect(root.getAttribute("data-theme")).toBe("light");
    applyThemeAttr(root, "system");
    expect(root.hasAttribute("data-theme")).toBe(false);
  });

  it("루트가 없어도 죽지 않는다", () => {
    expect(() => applyThemeAttr(null, "dark")).not.toThrow();
  });
});

describe("localStorage 영속", () => {
  it("쓴 값을 다시 읽는다", () => {
    const s = fakeStorage();
    writeThemePref(s, "dark");
    expect(s.data.get(THEME_STORAGE_KEY)).toBe("dark");
    expect(readThemePref(s)).toBe("dark");
  });

  it("저장된 게 없으면 system", () => {
    expect(readThemePref(fakeStorage())).toBe("system");
  });

  it("저장소가 없거나 던져도 system으로 살아난다", () => {
    expect(readThemePref(null)).toBe("system");
    expect(readThemePref(fakeStorage({}, true))).toBe("system");
    expect(() => writeThemePref(fakeStorage({}, true), "dark")).not.toThrow();
    expect(() => writeThemePref(null, "dark")).not.toThrow();
  });

  it("손상된 저장값도 앱을 못 망가뜨린다", () => {
    expect(readThemePref(fakeStorage({ [THEME_STORAGE_KEY]: "purple" }))).toBe("system");
  });
});
