/** tokens.css의 두 다크 블록이 어긋나지 않게 잡는다 (이슈 05 B).
 *
 *  다크 팔레트는 두 번 적혀 있다:
 *    1) prefers-color-scheme 미디어쿼리 안의 :root (시스템)
 *    2) data-theme 속성 선택자 (명시 선택)
 *  CSS만으로는 이 둘을 한 번만 쓸 방법이 없다(미디어쿼리 안의 선언을 밖에서
 *  재사용할 수 없다). 그래서 중복을 받아들이되, **드리프트는 테스트로 막는다** —
 *  한쪽만 고치면 "시스템 다크"와 "다크 선택"의 색이 달라지는데, 눈으로는
 *  잘 안 걸리는 종류의 버그다.
 *
 *  ⚠️ 이 파일의 이전 버전은 통째로 가짜였다. tokens.css 헤더 주석이 우선순위를
 *  설명하며 **선택자 문자열을 그대로 인용**하고 있어서, indexOf 마커가 전부
 *  주석(16~17행)에 먼저 걸렸고 세 블록이 모두 라이트 블록(23행)을 읽었다.
 *  → 핵심 단언이 항등식이 되어, 명시 다크의 --bg-app을 마젠타로 바꿔도 통과했다.
 *  그래서 지금은 (a) 주석을 먼저 지우고 (b) 여는 중괄호까지 포함해 마커를 걸며
 *  (c) 세 블록의 오프셋이 실제로 다른지를 **별도 테스트로 못 박는다**.
 *  이 파일을 고칠 때는 반드시 변이(예: 한쪽 다크 값만 바꾸기)로 실패를 확인할 것 —
 *  "통과한다"는 이 종류의 버그에서 아무 근거가 못 된다.
 */

import { describe, expect, it } from "vitest";

import CSS from "./tokens.css?raw";

/** 주석을 같은 길이의 공백으로 치환 — 오프셋이 원본과 그대로 맞아
 *  실패 메시지의 위치가 tokens.css 실제 위치를 가리킨다. */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));
}

const SRC = stripComments(CSS);

/** 마커는 **여는 중괄호까지** 포함한다 — 선택자만 쓰면 주석 인용에 걸린다. */
const LIGHT_MARKER = "\n:root {";
const SYSTEM_DARK_MARKER = ':root:not([data-theme="light"]) {';
const EXPLICIT_DARK_MARKER = '\n:root[data-theme="dark"] {';
const MEDIA_MARKER = "\n@media (prefers-color-scheme: dark) {";

function offsetOf(marker: string): number {
  const at = SRC.indexOf(marker);
  if (at < 0) throw new Error(`tokens.css에서 못 찾음: ${JSON.stringify(marker)}`);
  if (SRC.indexOf(marker, at + 1) >= 0) {
    throw new Error(`마커가 여러 번 매치된다(모호함): ${JSON.stringify(marker)}`);
  }
  return at;
}

/** 마커가 여는 블록에서 ``--name: value;`` 를 순서 무관 맵으로. */
function declarationsAt(marker: string): Record<string, string> {
  const open = SRC.indexOf("{", offsetOf(marker));
  let depth = 0;
  let end = -1;
  for (let i = open; i < SRC.length; i += 1) {
    if (SRC[i] === "{") depth += 1;
    else if (SRC[i] === "}") {
      depth -= 1;
      if (depth === 0) {
        end = i;
        break;
      }
    }
  }
  if (end < 0) throw new Error(`닫히지 않은 블록: ${JSON.stringify(marker)}`);
  const out: Record<string, string> = {};
  for (const m of SRC.slice(open + 1, end).matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
    out[m[1]] = m[2].trim();
  }
  return out;
}

const light = declarationsAt(LIGHT_MARKER);
const systemDark = declarationsAt(SYSTEM_DARK_MARKER);
const explicitDark = declarationsAt(EXPLICIT_DARK_MARKER);

describe("tokens.css 파싱 자체가 진짜인지", () => {
  // 이 describe가 없으면 아래 단언들이 조용히 항등식이 될 수 있다 (실제로 그랬다).
  it("세 블록이 서로 다른 위치에서 잡힌다", () => {
    const offsets = {
      light: offsetOf(LIGHT_MARKER),
      systemDark: offsetOf(SYSTEM_DARK_MARKER),
      explicitDark: offsetOf(EXPLICIT_DARK_MARKER),
    };
    expect(new Set(Object.values(offsets)).size, JSON.stringify(offsets)).toBe(3);
  });

  it("세 블록이 모두 실전 규모의 토큰을 담고 있다 (빈 맵이면 비교가 무의미)", () => {
    expect(Object.keys(light).length).toBeGreaterThan(100);
    expect(Object.keys(systemDark).length).toBeGreaterThan(100);
    expect(Object.keys(explicitDark).length).toBeGreaterThan(100);
  });

  it("다크 블록이 라이트 블록을 잘못 읽고 있지 않다", () => {
    // 마커가 주석에 걸려 셋 다 라이트를 읽던 것이 원래 버그다.
    expect(systemDark["--bg-app"]).not.toBe(light["--bg-app"]);
    expect(explicitDark["--bg-app"]).not.toBe(light["--bg-app"]);
  });
});

describe("tokens.css 다크 블록", () => {
  it("시스템 다크와 명시 다크가 같은 토큰을 같은 값으로 정의한다", () => {
    expect(explicitDark).toEqual(systemDark);
  });

  it("다크가 라이트의 토큰 집합을 통째로 덮는다 (덜 덮인 토큰 = 흰 잔재)", () => {
    const missing = Object.keys(light).filter((k) => !(k in systemDark));
    expect(missing).toEqual([]);
  });

  it("다크가 라이트에 없는 토큰을 새로 만들지 않는다", () => {
    const extra = Object.keys(systemDark).filter((k) => !(k in light));
    expect(extra).toEqual([]);
  });

  it("모든 다크 값이 라이트와 실제로 다르다 — 빠뜨린 토큰 잡기", () => {
    // --accent-fg만 예외: 라이트/다크 모두 컬러 버튼 위 흰 글자다.
    const same = Object.keys(light).filter(
      (k) => light[k] === systemDark[k] && k !== "--accent-fg",
    );
    expect(same).toEqual([]);
  });

  it("명시 선택 블록이 미디어쿼리보다 **뒤에** 온다 (같은 특정도라 순서가 승부)", () => {
    // 주석이 아니라 실제 at-rule/규칙의 위치를 잰다.
    expect(offsetOf(EXPLICIT_DARK_MARKER)).toBeGreaterThan(offsetOf(MEDIA_MARKER));
  });
});
