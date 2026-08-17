import { describe, expect, it } from "vitest";

import tokensCss from "./tokens.css?raw";

import {
  CATEGORY_COLOR_VAR,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  NODE_CATEGORIES,
  categoryColorVar,
} from "./node-categories";

// 백엔드 ``NodeCategory`` 열거값을 **손으로 옮긴 사본**
// (backend/src/swing_trader/nodes/base.py:75).
//
// 한계를 분명히 해 둔다: 이 배열은 백엔드에 카테고리가 **추가**되는 방향은
// 잡지 못한다(사본도 같이 안 고치면 그대로 통과). 실제로 났던 사고가 바로 그
// 방향이었다 — 그래서 '추가' 방향은 탐지가 아니라 **성립 불가**로 막는다:
//   1) groupNodesByCategory가 order에 없는 카테고리를 뒤에 붙인다(node-search.ts)
//   2) 라벨은 `?? category`, 색은 categoryColor()가 폴백한다
//   3) App이 라이브러리 로드 시 미등록 카테고리를 DEV 콘솔로 경고한다(실응답 기준)
// 이 파일이 잡는 것은 반대 방향(프론트 목록에서 카테고리가 빠지는 것)과
// 라벨·색·순서의 누락뿐이다.
const BACKEND_CATEGORIES = [
  "source",
  "filter",
  "score",
  "combine",
  "output",
  "meta",
  "liquidation",
];

describe("노드 카테고리 정합", () => {
  it("백엔드 registry가 노출하는 카테고리를 프론트 단일 출처가 전부 포함한다", () => {
    const front = new Set<string>(NODE_CATEGORIES);
    const missing = BACKEND_CATEGORIES.filter((c) => !front.has(c));
    expect(missing).toEqual([]);
  });

  // CATEGORY_ORDER는 NODE_CATEGORIES의 **별칭**이라 둘을 맞대면 항등식이다.
  // 진짜 계약은 문서 주석이 말하는 것 — "팔레트 표시 순서 = 백엔드 열거 순서".
  // 그래서 독립 사본인 BACKEND_CATEGORIES와 **순서까지** 맞댄다.
  it("팔레트 순서가 백엔드 열거 순서와 같다 (정렬하지 않고 그대로)", () => {
    expect([...CATEGORY_ORDER]).toEqual(BACKEND_CATEGORIES);
  });

  it("모든 카테고리 라벨이 존재하고 서로 겹치지 않는다", () => {
    // toBeTruthy만으로는 라벨 두 개가 같아도 통과한다 — 그러면 팔레트에
    // 같은 이름의 섹션이 두 개 생겨 어느 쪽이 무엇인지 알 수 없다.
    const labels = NODE_CATEGORIES.map((c) => CATEGORY_LABEL[c]);
    expect(labels.filter((l) => !l || l.trim() === "")).toEqual([]);
    expect(new Set(labels).size).toBe(NODE_CATEGORIES.length);
  });

  it("모든 카테고리에 미니맵·배지용 색 토큰이 있고, tokens.css가 그 토큰을 정의한다", () => {
    // 이슈 05 이후 색은 tokens.css가 소유한다. 여기서 검사할 것은
    // "토큰 이름이 있다"가 아니라 **그 이름이 실제로 정의돼 있다**는 것 —
    // 오타 난 토큰 이름은 브라우저에서 조용히 빈 색이 되기 때문.
    for (const category of NODE_CATEGORIES) {
      const name = CATEGORY_COLOR_VAR[category];
      expect(name).toMatch(/^--cat-/);
      expect(tokensCss).toContain(`${name}:`);
    }
  });

  it("미지 카테고리는 --cat-unknown으로 폴백한다", () => {
    expect(categoryColorVar("이런건없다")).toBe("--cat-unknown");
  });

  it("liquidation 라벨은 '청산'이다", () => {
    expect(CATEGORY_LABEL.liquidation).toBe("청산");
  });
});
