import { describe, expect, it } from "vitest";

import {
  CATEGORY_COLOR,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  NODE_CATEGORIES,
} from "./node-categories";

// 백엔드 ``NodeCategory`` 열거값 사본 (backend/src/swing_trader/nodes/base.py:75).
// 백엔드에 카테고리가 늘었는데 프론트 단일 출처에 반영되지 않으면 그 카테고리의
// 노드는 팔레트에 아예 렌더되지 않는다 — ``liquidation``이 실제로 그렇게 사라졌다
// (.scratch/product-benchmark/issues/02 A항). 이 배열이 회귀 고정 장치다.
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
