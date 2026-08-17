/** 색 리터럴 0건 게이트 (.scratch/product-benchmark/issues/05 A 마지막 항목).
 *
 *  이슈 05의 실제 실패 모드는 "CSS만 훑고 .tsx를 놓치는 것"이었다
 *  (MonthlyReturnsTable의 ``TEXT_STRONG = "#1a1a1a"``이 인라인 style로
 *  들어가 다크에서 확정적으로 깨졌다). 그래서 이 테스트는 **CSS와 TS/TSX를
 *  같이** 훑는다.
 *
 *  허용 파일은 둘뿐이다:
 *   - ``tokens.css`` — 색의 단일 출처
 *   - ``theme.ts``   — JS가 색을 문자열로 필요로 하는 자리(lightweight-charts,
 *                      미니맵)의 게이트웨이. 리터럴은 전부 폴백 값.
 *  이 파일 자신은 검사 대상에서 뺀다 — 아래 "나쁜 예" 문자열이 자기 자신을
 *  잡아버리기 때문(테스트가 자기 규칙의 예외인 게 아니라, 규칙의 서술이라서).
 */

import { describe, expect, it } from "vitest";

// node:fs 대신 Vite의 ?raw — 앱 tsconfig에는 node 타입이 없다(있어서도 안 된다).
const SOURCES = import.meta.glob<string>("./*.{css,ts,tsx}", {
  eager: true,
  query: "?raw",
  import: "default",
});

const ALLOWED = new Set(["tokens.css", "theme.ts", "no-hardcoded-colors.test.ts"]);

/** ``#rgb`` / ``#rrggbb`` / ``#rrggbbaa`` / ``rgb()`` / ``hsl()`` */
const COLOR = /#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|\brgba?\(|\bhsla?\(/g;

/** 토큰을 통해 색이 들어오는 형태는 하드코딩이 아니다.
 *  ``rgba(var(--up-rgb), 0.4)`` — 값 크기에 비례한 알파처럼 CSS만으로는
 *  못 하는 계산이 남는 자리. 색 성분 자체는 토큰이 소유한다. */
const VIA_TOKEN = /\brgba?\(\s*(?:var\(--[\w-]+\)|\$\{[^}]*\})/g;

/** CSS/JS 블록 주석과 줄 주석 — 옛 색을 적어 둔 설명은 렌더에 영향이 없다. */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function scan(name: string): string[] {
  const text = stripComments(SOURCES[`./${name}`]).replace(VIA_TOKEN, "");
  const hits: string[] = [];
  for (const line of text.split("\n")) {
    for (const m of line.matchAll(COLOR)) hits.push(`${name}: ${line.trim()} (${m[0]})`);
  }
  return hits;
}

const targets = Object.keys(SOURCES)
  .map((k) => k.replace(/^\.\//, ""))
  .filter((f) => !ALLOWED.has(f))
  .sort();

describe("하드코딩 색 0건", () => {
  it("검사 대상이 실제로 잡혀 있다 (glob이 조용히 비면 이 게이트는 무의미)", () => {
    expect(targets.length).toBeGreaterThan(40);
    expect(targets).toContain("App.module.css");
    expect(targets).toContain("MonthlyReturnsTable.tsx");
    expect(targets).toContain("BacktestMetricsView.tsx");
    expect(targets).toContain("node-categories.ts");
  });

  it("tokens.css / theme.ts 밖에는 색 리터럴이 없다", () => {
    const hits = targets.flatMap(scan);
    expect(hits).toEqual([]);
  });

  it("tokens.css는 스펙이 요구한 토큰을 전부 정의한다", () => {
    const tokens = SOURCES["./tokens.css"];
    const required = [
      "--bg-app", "--bg-surface", "--bg-raised", "--border", "--border-strong",
      "--text", "--text-muted", "--text-faint", "--accent", "--accent-fg",
      "--positive", "--negative", "--warning",
      "--cat-source", "--cat-filter", "--cat-score", "--cat-combine",
      "--cat-output", "--cat-meta", "--cat-liquidation",
    ];
    for (const name of required) expect(tokens).toContain(`${name}:`);
  });
});
