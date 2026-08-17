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

  it("순서 배열에 없는 카테고리는 무시한다", () => {
    const groups = groupNodesByCategory(LIBRARY, "", ["source"]);
    expect(groups.map((g) => g.category)).toEqual(["source"]);
  });
});
