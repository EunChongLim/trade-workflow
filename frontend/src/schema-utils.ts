import type { JsonSchema, JsonSchemaProperty } from "./types";

export function defaultParamsFromSchema(
  schema: JsonSchema,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) {
      out[key] = prop.default;
    }
  }
  return out;
}

export type FieldKind =
  | "string"
  | "date"
  | "integer"
  | "number"
  | "boolean"
  | "array"
  | "enum"
  | "unknown";

export interface FieldShape {
  kind: FieldKind;
  /** enum 옵션 (kind = "enum"일 때). */
  enumValues?: unknown[];
  /** 배열 element 타입 (kind = "array"일 때). MVP는 string/number 만 지원. */
  itemKind?: "string" | "integer" | "number" | "boolean";
  /** null을 추가로 허용. anyOf[..., null] 패턴에서 추출. */
  nullable?: boolean;
  /** 분석 대상 원본 (검증 힌트용). */
  source: JsonSchemaProperty;
}

/**
 * pydantic v2가 만들어내는 JSON Schema를 ParameterPanel 입력 타입으로 분류한다.
 *
 * - ``Literal["A", "B"]`` → ``enum``
 * - ``list[T]`` → ``array``
 * - ``int | None`` → ``integer`` + nullable
 * - 그 외 primitive는 그대로
 */
export function classifyField(prop: JsonSchemaProperty): FieldShape {
  // anyOf 안에 null이 끼어있으면 nullable로 처리하고 non-null 첫 항목으로 재분류
  if (prop.anyOf && prop.anyOf.length > 0) {
    const nonNull = prop.anyOf.filter((p) => p.type !== "null");
    const nullable = nonNull.length !== prop.anyOf.length;
    if (nonNull.length === 1) {
      const inner = classifyField({ ...nonNull[0], default: prop.default });
      return { ...inner, nullable: nullable || inner.nullable, source: prop };
    }
  }

  if (prop.enum && prop.enum.length > 0) {
    return { kind: "enum", enumValues: prop.enum, source: prop };
  }

  // pydantic date 필드 (type=string, format=date) → 날짜 선택 입력
  if (prop.type === "string" && prop.format === "date") {
    return { kind: "date", source: prop };
  }

  switch (prop.type) {
    case "string":
    case "integer":
    case "number":
    case "boolean":
      return { kind: prop.type, source: prop };
    case "array": {
      const inner = prop.items?.type;
      const itemKind: FieldShape["itemKind"] =
        inner === "string" || inner === "integer" || inner === "number" || inner === "boolean"
          ? inner
          : "string";
      return { kind: "array", itemKind, source: prop };
    }
    default:
      return { kind: "unknown", source: prop };
  }
}
