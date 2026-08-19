/** 토큰 **역할** 게이트 — 색 리터럴이 아니라 "틀린 토큰"을 잡는다 (감사 F-1).
 *
 *  왜 별도 게이트가 필요한가
 *  ─────────────────────────
 *  no-hardcoded-colors.test.ts는 "색이 토큰을 통해 들어오는가"만 본다.
 *  F-1은 그 검사를 **통과한 채로** 깨졌다:
 *
 *      select.input { background-color: var(--accent-fg); }
 *
 *  ``--accent-fg``는 *강조색 위에 올리는 글자색*이라 라이트·다크 모두
 *  ``#ffffff``다. 배경으로 쓰면 다크에서 흰 배경 + (color-scheme가 정하는)
 *  흰 글자 → 글자가 사라진다. 리터럴은 0건인데 화면은 읽을 수 없었다.
 *
 *  그래서 규칙을 하나 더 둔다: **토큰 이름이 선언하는 역할과 쓰이는 속성이
 *  맞아야 한다.**
 *   - 전경 토큰(``--text*`` / ``--*-fg``) → ``background`` 자리에 금지
 *   - 배경 토큰(``--bg-*``)             → ``color`` 자리에 금지
 *
 *  대비비(contrast) 계산 대신 이 이름 규칙을 고른 이유: 이 저장소의 색은
 *  이미 이름으로 역할을 선언하고 있고(팔레트 주석이 그 계약을 적어 둔다),
 *  대비비 검사는 var() 체인·알파 합성·color-scheme 기본값까지 재구현해야
 *  같은 한 줄을 잡는다. 실패 모드가 "역할 혼동"이므로 역할로 막는 게
 *  같은 부류를 잡는 최소 장치다.
 *
 *  ⚠️ 이 파일은 검사 대상에서 빠진다 — 위 "나쁜 예"가 자기 자신을 잡는다.
 */

import { describe, expect, it } from "vitest";

const SOURCES = import.meta.glob<string>("./*.{css,ts,tsx}", {
  eager: true,
  query: "?raw",
  import: "default",
});

const ALLOWED = new Set(["token-roles.test.ts"]);

/** 전경 역할을 이름으로 선언한 토큰. */
function isForegroundToken(name: string): boolean {
  return name === "--text" || name.startsWith("--text-") || name.endsWith("-fg");
}

/** 배경 역할을 이름으로 선언한 토큰. */
function isBackgroundToken(name: string): boolean {
  return name.startsWith("--bg-");
}

/** ``background`` / ``background-color`` / (JSX) ``backgroundColor`` 선언.
 *  앞의 경계 문자로 ``--bypass-banner-bg:`` 같은 커스텀 속성 정의를 배제한다. */
const BACKGROUND_DECL = /(?:^|[\s;{,])(?:background|background-color|backgroundColor)\s*:\s*([^;}\n]*)/g;
/** ``color`` 선언만 — 앞이 ``-``면(=``background-color``) 매치되지 않는다. */
const COLOR_DECL = /(?:^|[\s;{,])color\s*:\s*([^;}\n]*)/g;

const VAR_REF = /var\(\s*(--[\w-]+)/g;

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function scan(name: string): string[] {
  const text = stripComments(SOURCES[`./${name}`]);
  const hits: string[] = [];
  const check = (
    decl: RegExp,
    bad: (token: string) => boolean,
    why: (token: string) => string,
  ) => {
    for (const m of text.matchAll(decl)) {
      for (const v of m[1].matchAll(VAR_REF)) {
        if (bad(v[1])) hits.push(`${name}: ${m[0].trim()} — ${why(v[1])}`);
      }
    }
  };
  check(
    BACKGROUND_DECL,
    isForegroundToken,
    (t) => `${t}는 전경(글자) 토큰이다. 배경에는 --bg-* 계열을 쓸 것`,
  );
  check(
    COLOR_DECL,
    isBackgroundToken,
    (t) => `${t}는 배경 토큰이다. 글자색에는 --text* 계열을 쓸 것`,
  );
  return hits;
}

const targets = Object.keys(SOURCES)
  .map((k) => k.replace(/^\.\//, ""))
  .filter((f) => !ALLOWED.has(f))
  .sort();

describe("토큰 역할 정합", () => {
  it("검사 대상이 실제로 잡혀 있다 (glob이 조용히 비면 이 게이트는 무의미)", () => {
    expect(targets.length).toBeGreaterThan(40);
    expect(targets).toContain("ParameterPanel.module.css");
    expect(targets).toContain("App.module.css");
    expect(targets).toContain("tokens.css");
  });

  it("전경 토큰이 배경 자리에, 배경 토큰이 글자색 자리에 쓰이지 않는다", () => {
    expect(targets.flatMap(scan)).toEqual([]);
  });

  it("규칙 자체가 살아 있다 (F-1을 그대로 재현하면 잡힌다)", () => {
    // 회귀 고정의 고정 — 정규식/판별식을 느슨하게 고치면 여기서 먼저 깨진다.
    const sample = "select.input {\n  background-color: var(--accent-fg);\n}";
    SOURCES["./__probe__.css"] = sample;
    try {
      expect(scan("__probe__.css")).toHaveLength(1);
    } finally {
      delete SOURCES["./__probe__.css"];
    }
  });
});
