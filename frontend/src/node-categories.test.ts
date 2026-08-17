import { describe, expect, it } from "vitest";

import {
  CATEGORY_COLOR,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  NODE_CATEGORIES,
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

  it("팔레트 순서(CATEGORY_ORDER)가 모든 카테고리를 빠짐없이 담는다", () => {
    expect([...CATEGORY_ORDER].sort()).toEqual([...NODE_CATEGORIES].sort());
  });

  it("모든 카테고리에 한국어/영문 라벨이 있다", () => {
    for (const category of NODE_CATEGORIES) {
      expect(CATEGORY_LABEL[category]).toBeTruthy();
    }
  });

  it("모든 카테고리에 미니맵·배지용 색이 있다", () => {
    for (const category of NODE_CATEGORIES) {
      expect(CATEGORY_COLOR[category]).toMatch(/^#[0-9a-f]{6}$/i);
    }
  });

  it("liquidation 라벨은 '청산'이다", () => {
    expect(CATEGORY_LABEL.liquidation).toBe("청산");
  });
});
