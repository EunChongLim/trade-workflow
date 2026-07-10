import { describe, expect, it } from "vitest";

import {
  classifyField,
  defaultParamsFromSchema,
  groupParamEntries,
  isGroupOpenByDefault,
} from "./schema-utils";
import type { JsonSchema, JsonSchemaProperty } from "./types";

describe("groupParamEntries — 점진적 공개 그룹 분할", () => {
  // Trade 노드(17개 파라미터 아웃라이어)의 [백테스트]/[실험] 그룹 접기
  // (.scratch/streamsets-ux/issues/04)
  const entries: [string, JsonSchemaProperty][] = [
    ["mode", { type: "string" }],
    ["start_date", { type: "string", group: "백테스트" }],
    ["tax_pct", { type: "number", group: "백테스트" }],
    ["block_readd_same_day", { type: "boolean", group: "실험" }],
  ];

  it("splits ungrouped body from named groups preserving order", () => {
    const view = groupParamEntries(entries);
    expect(view.ungrouped.map(([k]) => k)).toEqual(["mode"]);
    expect(view.groups.map((g) => g.name)).toEqual(["백테스트", "실험"]);
    expect(view.groups[0].entries.map(([k]) => k)).toEqual([
      "start_date",
      "tax_pct",
    ]);
  });

  it("returns no groups when schema has no group hints", () => {
    const view = groupParamEntries([["a", { type: "string" }]]);
    expect(view.groups).toEqual([]);
    expect(view.ungrouped).toHaveLength(1);
  });
});

describe("isGroupOpenByDefault — 현재 mode와 무관한 그룹은 기본 접힘", () => {
  it("opens 백테스트 group only when mode is 백테스트", () => {
    expect(isGroupOpenByDefault("백테스트", "백테스트")).toBe(true);
    expect(isGroupOpenByDefault("백테스트", "실테스트")).toBe(false);
    expect(isGroupOpenByDefault("백테스트", undefined)).toBe(false);
  });

  it("keeps 실험 group closed regardless of mode", () => {
    expect(isGroupOpenByDefault("실험", "백테스트")).toBe(false);
  });
});

describe("classifyField — dict (pydantic v2 dict[str, T])", () => {
  it("classifies dict[str, float] as kind=dict with valueKind=number", () => {
    const shape = classifyField({
      type: "object",
      additionalProperties: { type: "number" },
    });
    expect(shape.kind).toBe("dict");
    expect(shape.valueKind).toBe("number");
  });

  it("classifies dict[str, str] as kind=dict with valueKind=string", () => {
    const shape = classifyField({
      type: "object",
      additionalProperties: { type: "string" },
    });
    expect(shape.kind).toBe("dict");
    expect(shape.valueKind).toBe("string");
  });

  it("falls back to valueKind=string when additionalProperties is missing", () => {
    const shape = classifyField({ type: "object" });
    expect(shape.kind).toBe("dict");
    expect(shape.valueKind).toBe("string");
  });
});

describe("defaultParamsFromSchema — required dict seeding", () => {
  it("seeds required dict[str, T] field with empty object (no default)", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: {
        weights: {
          type: "object",
          additionalProperties: { type: "number" },
        },
      },
      required: ["weights"],
    };
    expect(defaultParamsFromSchema(schema)).toEqual({ weights: {} });
  });

  it("preserves explicit default over empty-object seed", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: {
        weights: {
          type: "object",
          additionalProperties: { type: "number" },
          default: { score_volume: 0.5 },
        },
      },
    };
    expect(defaultParamsFromSchema(schema)).toEqual({
      weights: { score_volume: 0.5 },
    });
  });

  it("still seeds primitives with their defaults", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: {
        avg_period: { type: "integer", default: 20 },
        weights: {
          type: "object",
          additionalProperties: { type: "number" },
        },
      },
    };
    expect(defaultParamsFromSchema(schema)).toEqual({
      avg_period: 20,
      weights: {},
    });
  });
});

describe("formatKoreanUnit — 큰 정수의 한글 단위 hint", () => {
  it("returns null for values under 10,000", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(0)).toBeNull();
    expect(formatKoreanUnit(9999)).toBeNull();
    expect(formatKoreanUnit(-9999)).toBeNull();
    expect(formatKoreanUnit(0.5)).toBeNull();
  });

  it("formats exact 만 unit boundary", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(10_000)).toBe("1만");
    expect(formatKoreanUnit(50_000)).toBe("5만");
  });

  it("formats 억 with zero 만 part omitted", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(100_000_000)).toBe("1억");
    expect(formatKoreanUnit(10_000_000_000)).toBe("100억");
    expect(formatKoreanUnit(1_500_000_000)).toBe("15억");
  });

  it("formats mixed 억 and 만", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    // 1,2345,0000 = 1억 2345만
    expect(formatKoreanUnit(123_450_000)).toBe("1억 2345만");
    // 1234만 5678
    expect(formatKoreanUnit(12_345_678)).toBe("1234만 5678");
  });

  it("formats 조 unit", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(1_000_000_000_000)).toBe("1조");
    expect(formatKoreanUnit(2_500_000_000_000)).toBe("2조 5000억");
  });

  it("preserves sign for negative values", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(-100_000_000)).toBe("-1억");
    expect(formatKoreanUnit(-12_345_678)).toBe("-1234만 5678");
  });

  it("returns null for NaN and Infinity", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    expect(formatKoreanUnit(Number.NaN)).toBeNull();
    expect(formatKoreanUnit(Number.POSITIVE_INFINITY)).toBeNull();
    expect(formatKoreanUnit(Number.NEGATIVE_INFINITY)).toBeNull();
  });

  it("truncates decimal portion (정수부만 변환)", async () => {
    const { formatKoreanUnit } = await import("./schema-utils");
    // 100억 + 약간 → 100억으로 truncate (소수 무시)
    expect(formatKoreanUnit(10_000_000_000.7)).toBe("100억");
  });
});
