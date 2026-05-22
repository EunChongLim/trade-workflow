import { describe, expect, it } from "vitest";

import { classifyField, defaultParamsFromSchema } from "./schema-utils";
import type { JsonSchema } from "./types";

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
