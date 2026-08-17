/** tokens.css의 두 다크 블록이 어긋나지 않게 잡는다 (이슈 05 B).
 *
 *  다크 팔레트는 두 번 적혀 있다:
 *    1) ``@media (prefers-color-scheme: dark) :root:not([data-theme="light"])``  — 시스템
 *    2) ``:root[data-theme="dark"]``                                            — 명시 선택
 *  CSS만으로는 이 둘을 한 번만 쓸 방법이 없다(미디어쿼리 안의 선언을 밖에서
 *  재사용할 수 없다). 그래서 중복을 받아들이되, **드리프트는 테스트로 막는다** —
 *  한쪽만 고치면 "시스템 다크"와 "다크 선택"의 색이 달라지는데, 눈으로는
 *  잘 안 걸리는 종류의 버그다.
 */

import { describe, expect, it } from "vitest";

import CSS from "./tokens.css?raw";

/** 선택자 뒤 중괄호 블록에서 ``--name: value;`` 를 순서 무관 맵으로. */
function declarationsAfter(marker: string): Record<string, string> {
  const start = CSS.indexOf(marker);
  expect(start, `선택자를 못 찾음: ${marker}`).toBeGreaterThan(-1);
  const open = CSS.indexOf("{", start + marker.length);
  let depth = 0;
  let end = open;
  for (let i = open; i < CSS.length; i += 1) {
    if (CSS[i] === "{") depth += 1;
    else if (CSS[i] === "}") {
      depth -= 1;
      if (depth === 0) {
        end = i;
        break;
      }
    }
  }
  const body = CSS.slice(open + 1, end);
  const out: Record<string, string> = {};
  for (const m of body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
    out[m[1]] = m[2].trim();
  }
  return out;
}

const light = declarationsAfter("\n:root {");
const systemDark = declarationsAfter(':root:not([data-theme="light"])');
const explicitDark = declarationsAfter(':root[data-theme="dark"]');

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
    expect(CSS.indexOf(':root[data-theme="dark"]')).toBeGreaterThan(
      CSS.indexOf("@media (prefers-color-scheme: dark)"),
    );
  });
});
