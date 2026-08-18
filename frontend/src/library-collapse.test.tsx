/** 라이브러리 접기 버튼이 검색바에 가려 클릭이 먹히던 회귀 잠금 (감사 D4).
 *
 *  실측된 증상: 접기 버튼 rect `y 56~72`(16px) 중 **아래 8px를 sticky 검색바
 *  (`y 64~113`)가 덮어** 글리프 중앙 클릭이 검색바에 먹혔다. 히트테스트 56개
 *  중 28개 실패, 폭 200~560 전 구간 동일.
 *
 *  뿌리는 두 가지였다.
 *   1. 검색바가 `margin-top: -12px`로 **앞 형제(패널 헤더) 위로 올라탔다** —
 *      `z-index: 2`까지 있어 포인터를 가로챈다.
 *   2. 헤더와 목록이 **같은 스크롤 상자** 안에 있었다 — sticky 오버레이와
 *      겹칠 수 있는 구조 자체가 성립했다.
 *
 *  jsdom에는 레이아웃이 없어 "픽셀이 겹치는가"는 여기서 못 잰다(라이브 히트
 *  테스트로 따로 확인). 대신 **겹침을 가능하게 하는 메커니즘**을 잠근다 —
 *  이런 종류는 눈으로만 확인하면 반드시 다시 깨진다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import appStyles from "./App.module.css";
import libraryStyles from "./LibraryPanel.module.css";
import { LibraryPanel } from "./LibraryPanel";

const CSS = import.meta.glob<string>("./*.module.css", {
  eager: true,
  query: "?raw",
  import: "default",
});

interface CssRule {
  file: string;
  selector: string;
  body: string;
}

/** `selector { body }` 블록을 납작하게 뽑는다 (중첩·@media 안쪽도 그대로 잡힘). */
function rules(): CssRule[] {
  const out: CssRule[] = [];
  for (const [path, text] of Object.entries(CSS)) {
    const file = path.replace(/^\.\//, "");
    const stripped = text.replace(/\/\*[\s\S]*?\*\//g, ""); // 주석 제거 — 셀렉터에 섞인다
    for (const m of stripped.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const selector = m[1].trim().replace(/\s+/g, " ");
      if (selector.startsWith("@")) continue; // at-rule 헤더 — 안쪽 블록이 따로 잡힌다
      out.push({ file, selector, body: m[2] });
    }
  }
  return out;
}

/** 선언 하나를 읽는다 (마지막 선언이 이긴다 — CSS와 같은 규칙). */
function decl(body: string, prop: string): string | null {
  const hits = [...body.matchAll(new RegExp(`(?:^|;)\\s*${prop}\\s*:([^;]+)`, "g"))];
  return hits.length > 0 ? hits[hits.length - 1][1].trim() : null;
}

/** 축약형 `margin: a b c d` 포함한 유효 margin-top. 못 읽으면 null. */
function marginTop(body: string): number | null {
  const longhand = decl(body, "margin-top");
  if (longhand !== null) return parseFloat(longhand);
  const shorthand = decl(body, "margin");
  if (shorthand === null) return null;
  const first = shorthand.split(/\s+/)[0];
  const px = parseFloat(first);
  return Number.isNaN(px) ? null : px;
}

function ruleOf(file: string, selector: string): CssRule {
  const found = rules().find((r) => r.file === file && r.selector === selector);
  if (!found) throw new Error(`${file}에 ${selector} 규칙이 없다`);
  return found;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("D4 — sticky 오버레이가 앞 형제를 덮지 않는다", () => {
  it("검사 대상 CSS가 실제로 잡혀 있다 (glob이 조용히 비면 무의미한 게이트)", () => {
    const files = new Set(rules().map((r) => r.file));
    expect(files.has("App.module.css")).toBe(true);
    expect(files.has("LibraryPanel.module.css")).toBe(true);
    expect(rules().length).toBeGreaterThan(100);
  });

  it("position:sticky 규칙에 음수 margin-top이 하나도 없다", () => {
    const offenders = rules()
      .filter((r) => /position\s*:\s*sticky/.test(r.body))
      .filter((r) => (marginTop(r.body) ?? 0) < 0)
      .map((r) => `${r.file} ${r.selector} (margin-top ${marginTop(r.body)}px)`);
    // 음수 margin-top + sticky = "앞 형제 위로 올라타는 오버레이" = D4 그 자체.
    expect(offenders).toEqual([]);
  });

  it("검색바 sticky top이 음수가 아니다 — 스크롤 상자 안쪽에 붙는다", () => {
    const bar = ruleOf("LibraryPanel.module.css", ".searchBar");
    expect(decl(bar.body, "position")).toBe("sticky");
    expect(parseFloat(decl(bar.body, "top") ?? "NaN")).toBeGreaterThanOrEqual(0);
  });
});

describe("D4 — 접기 버튼은 스크롤 컨테이너 밖에 있다", () => {
  it("aside(.library)는 스크롤 상자가 아니고, 목록(.panel)이 스크롤한다", () => {
    const aside = ruleOf("App.module.css", ".library");
    expect(decl(aside.body, "overflow")).toBe("hidden");
    expect(decl(aside.body, "overflow-y")).toBeNull();

    const panel = ruleOf("LibraryPanel.module.css", ".panel");
    expect(decl(panel.body, "overflow-y")).toBe("auto");
  });

  it("접기 버튼 히트 타깃이 24×24 이상이다", () => {
    const btn = ruleOf("App.module.css", ".collapseButton");
    expect(parseFloat(decl(btn.body, "min-width") ?? "0")).toBeGreaterThanOrEqual(24);
    expect(parseFloat(decl(btn.body, "min-height") ?? "0")).toBeGreaterThanOrEqual(24);
  });

  it("검색바는 스크롤 컨테이너(.panel) 안에 있다 — 헤더와 형제가 아니다", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    const { container } = render(<LibraryPanel />);
    await waitFor(() => expect(screen.getByLabelText("노드 검색")).toBeInTheDocument());

    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain(libraryStyles.panel);
    // 검색바는 패널(스크롤 상자)의 자손 — 헤더(.libraryHeader)는 이 밖에 산다.
    expect(root.contains(screen.getByLabelText("노드 검색"))).toBe(true);
    expect(root.className).not.toContain(appStyles.libraryHeader);
  });
});
