/** 노드 카테고리 단일 출처 — 백엔드 ``NodeCategory``
 *  (backend/src/swing_trader/nodes/base.py)와 1:1.
 *
 *  라이브러리 팔레트·캔버스 색·타입 정의가 각자 목록을 들고 있어서
 *  ``liquidation``이 백엔드에만 존재하고 UI에는 아예 렌더되지 않는 사고가 났다.
 *  카테고리가 늘면 **이 파일만** 고치면 되도록 모아 둔다
 *  (회귀 고정: node-categories.test.ts).
 */

export const NODE_CATEGORIES = [
  "source",
  "filter",
  "score",
  "combine",
  "output",
  "meta",
  "liquidation",
] as const;

export type NodeCategoryName = (typeof NODE_CATEGORIES)[number];

/** 팔레트 섹션 표시 순서 — 백엔드 열거 순서를 그대로 따른다. */
export const CATEGORY_ORDER: readonly NodeCategoryName[] = NODE_CATEGORIES;

export const CATEGORY_LABEL: Record<NodeCategoryName, string> = {
  source: "Source",
  filter: "Filter",
  score: "Score",
  combine: "Combine",
  output: "Output",
  meta: "Meta",
  liquidation: "청산",
};

/** 카테고리 색 — CanvasNode/LibraryPanel CSS의 카테고리 색과 같은 값.
 *  미니맵(nodeColor)처럼 CSS 클래스를 못 쓰는 자리에서 재사용한다.
 *  (라운드 3에서 디자인 토큰으로 일괄 치환 예정) */
export const CATEGORY_COLOR: Record<NodeCategoryName, string> = {
  source: "#34c759",
  filter: "#0a84ff",
  score: "#af52de",
  combine: "#ff9500",
  output: "#ff3b30",
  meta: "#5856d6",
  liquidation: "#00c7be",
};

/** 미지 카테고리도 안전하게 색을 뽑는다 (백엔드 선행 배포 대비). */
export function categoryColor(category: string): string {
  return CATEGORY_COLOR[category as NodeCategoryName] ?? "#8e8e93";
}
