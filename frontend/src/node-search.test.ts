import { describe, expect, it } from "vitest";

import { filterNodes, groupNodesByCategory, matchesQuery } from "./node-search";
import type { NodeMeta } from "./types";

function meta(
  type: string,
  display_name: string,
  category: NodeMeta["category"],
  description = "",
): NodeMeta {
  return { type, display_name, category, description, params_schema: {} };
}

const LIBRARY: NodeMeta[] = [
  meta("universe", "전체 시장", "source", "KIS 전 종목 유니버스"),
  meta("volume_filter", "거래대금 필터", "filter", "거래대금 하한 컷"),
  meta("ma_filter", "이동평균 필터", "filter", "20일선 위/아래 판정"),
  meta("momentum_score", "모멘텀 점수", "score", "상대강도 스코어"),
  meta("liquidation_signal", "청산 신호", "liquidation", "보유 종목 청산 판정"),
];

describe("matchesQuery", () => {
  it("빈 검색어는 전부 통과", () => {
    expect(matchesQuery(LIBRARY[0], "")).toBe(true);
    expect(matchesQuery(LIBRARY[0], "   ")).toBe(true);
  });

  it("display_name 부분일치", () => {
    expect(matchesQuery(LIBRARY[1], "거래대금")).toBe(true);
    expect(matchesQuery(LIBRARY[1], "거래필터")).toBe(false); // 연속 부분문자열만
  });

  it("type 부분일치", () => {
    expect(matchesQuery(LIBRARY[1], "volume")).toBe(true);
    expect(matchesQuery(LIBRARY[1], "_filter")).toBe(true);
  });

  it("description 부분일치", () => {
    expect(matchesQuery(LIBRARY[2], "20일선")).toBe(true);
  });

  it("대소문자를 무시한다", () => {
    expect(matchesQuery(LIBRARY[0], "KIS")).toBe(true);
    expect(matchesQuery(LIBRARY[0], "kis")).toBe(true);
    expect(matchesQuery(LIBRARY[3], "MOMENTUM")).toBe(true);
  });

  it("검색어 앞뒤 공백은 무시한다", () => {
    expect(matchesQuery(LIBRARY[3], "  모멘텀  ")).toBe(true);
  });

  it("어디에도 없으면 false", () => {
    expect(matchesQuery(LIBRARY[0], "존재하지않는말")).toBe(false);
  });
});

describe("filterNodes", () => {
  it("빈 검색어면 원본 순서 그대로 전부", () => {
    expect(filterNodes(LIBRARY, "")).toEqual(LIBRARY);
  });

  it("매칭 항목만 원본 순서로 반환", () => {
    expect(filterNodes(LIBRARY, "filter").map((n) => n.type)).toEqual([
      "volume_filter",
      "ma_filter",
    ]);
  });

  it("매칭 0건이면 빈 배열", () => {
    expect(filterNodes(LIBRARY, "zzz")).toEqual([]);
  });
});

describe("groupNodesByCategory", () => {
  const order = ["source", "filter", "score", "liquidation"] as const;

  it("검색어가 없으면 카테고리 순서대로, total=matched", () => {
    const groups = groupNodesByCategory(LIBRARY, "", order);
    expect(groups.map((g) => [g.category, g.items.length, g.total])).toEqual([
      ["source", 1, 1],
      ["filter", 2, 2],
      ["score", 1, 1],
      ["liquidation", 1, 1],
    ]);
  });

  it("매칭 0건 섹션은 제외한다", () => {
    const groups = groupNodesByCategory(LIBRARY, "filter", order);
    expect(groups.map((g) => g.category)).toEqual(["filter"]);
  });

  it("필터 후/전 개수를 함께 돌려준다 (Filter (1/2) 표기용)", () => {
    const groups = groupNodesByCategory(LIBRARY, "이동평균", order);
    expect(groups).toHaveLength(1);
    expect(groups[0].items.map((n) => n.type)).toEqual(["ma_filter"]);
    expect(groups[0].total).toBe(2);
  });

  // A항 재발 방지 — 프론트 CATEGORY_ORDER에 없는 카테고리(백엔드 선행 배포)를
  // 렌더에서 빠뜨리면 그 노드는 팔레트에서 통째로 사라진다. 무시가 아니라
  // '뒤에 붙이기'가 계약이다.
  it("순서 배열에 없는 카테고리도 뒤에 붙여 렌더 대상에서 빠지지 않게 한다", () => {
    const withUnknown = [
      ...LIBRARY,
      meta("hedge_signal", "헤지 신호", "hedge" as NodeMeta["category"], ""),
    ];
    // order에 없는 것은 전부 뒤에 이름순으로 — hedge뿐 아니라 score·liquidation도.
    const groups = groupNodesByCategory(withUnknown, "", ["source", "filter"]);
    expect(groups.map((g) => g.category)).toEqual([
      "source",
      "filter",
      "hedge",
      "liquidation",
      "score",
    ]);
    expect(
      groups.find((g) => g.category === "hedge")?.items.map((n) => n.type),
    ).toEqual(["hedge_signal"]);
  });

  it("미등록 카테고리가 여럿이면 이름순으로 뒤에 붙인다", () => {
    const withUnknown = [
      meta("z_node", "Z", "zeta" as NodeMeta["category"]),
      meta("a_node", "A", "alpha" as NodeMeta["category"]),
    ];
    const groups = groupNodesByCategory(withUnknown, "", ["source"]);
    expect(groups.map((g) => g.category)).toEqual(["alpha", "zeta"]);
  });

  it("미등록 카테고리도 검색 필터를 똑같이 탄다", () => {
    const withUnknown = [
      ...LIBRARY,
      meta("hedge_signal", "헤지 신호", "hedge" as NodeMeta["category"], ""),
    ];
    expect(
      groupNodesByCategory(withUnknown, "헤지", ["source"]).map((g) => g.category),
    ).toEqual(["hedge"]);
    expect(
      groupNodesByCategory(withUnknown, "존재하지않는말", ["source"]),
    ).toEqual([]);
  });
});
