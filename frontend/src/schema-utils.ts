import type { JsonSchema, JsonSchemaProperty } from "./types";

/**
 * 큰 정수에 대한 한글 단위 hint 문자열 ('1억', '100억', '1234만 5678' 등).
 *
 * - 절댓값 < 10,000이면 ``null`` 반환 — 호출자가 hint 요소 자체를 안 그림.
 * - NaN/Infinity는 ``null``.
 * - 소수부는 무시(정수부만 변환). 사용자 입력이 정수형 단위의 가독성 보조이므로
 *   `commission_pct` 같은 소수 비율 필드는 자연스럽게 hint 없음(<10000).
 * - 음수: 부호 보존.
 */
export function formatKoreanUnit(n: number): string | null {
  if (!Number.isFinite(n)) return null;
  const sign = n < 0 ? "-" : "";
  const abs = Math.trunc(Math.abs(n));
  if (abs < 10_000) return null;
  // 만(10^4)·억(10^8)·조(10^12) 단위 분해. 큰 단위가 0이면 생략.
  const TRILLION = 1_000_000_000_000;
  const HUNDRED_M = 100_000_000;
  const TEN_K = 10_000;
  const parts: string[] = [];
  let rest = abs;
  const trillions = Math.floor(rest / TRILLION);
  rest -= trillions * TRILLION;
  if (trillions > 0) parts.push(`${trillions}조`);
  const hundredMs = Math.floor(rest / HUNDRED_M);
  rest -= hundredMs * HUNDRED_M;
  if (hundredMs > 0) parts.push(`${hundredMs}억`);
  const tenKs = Math.floor(rest / TEN_K);
  rest -= tenKs * TEN_K;
  if (tenKs > 0) parts.push(`${tenKs}만`);
  if (rest > 0) parts.push(`${rest}`);
  return `${sign}${parts.join(" ")}`;
}


export function defaultParamsFromSchema(
  schema: JsonSchema,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) {
      out[key] = prop.default;
    } else if (prop.type === "object") {
      // required dict 필드는 default가 없어도 빈 {}로 seed — undefined로 누락 방지.
      out[key] = {};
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
  | "dict"
  | "enum"
  | "unknown";

export interface FieldShape {
  kind: FieldKind;
  /** enum 옵션 (kind = "enum"일 때). */
  enumValues?: unknown[];
  /** 배열 element 타입 (kind = "array"일 때). MVP는 string/number 만 지원. */
  itemKind?: "string" | "integer" | "number" | "boolean";
  /** dict value 타입 (kind = "dict"일 때). MVP는 primitive만 지원. */
  valueKind?: "string" | "integer" | "number" | "boolean";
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
    case "object": {
      // pydantic v2의 ``dict[str, T]`` → ``{type:"object", additionalProperties:{type:T}}``.
      // 미지정/복잡한 value 스키마는 string 폴백.
      const inner = prop.additionalProperties?.type;
      const valueKind: FieldShape["valueKind"] =
        inner === "string" || inner === "integer" || inner === "number" || inner === "boolean"
          ? inner
          : "string";
      return { kind: "dict", valueKind, source: prop };
    }
    default:
      return { kind: "unknown", source: prop };
  }
}

// ── 점진적 공개 그룹 (StreamSets 중재 3번 영역 축소 이식) ────────────────────

export interface ParamGroupView {
  /** 그룹 힌트 없는 필드 — 항상 펼쳐진 본문 (선언 순서 유지). */
  ungrouped: [string, JsonSchemaProperty][];
  /** 그룹 힌트 필드 — 등장 순서대로 묶음. */
  groups: { name: string; entries: [string, JsonSchemaProperty][] }[];
}

/** params_schema 필드들을 group 힌트로 분할한다 — ParameterPanel 접기 섹션용. */
export function groupParamEntries(
  entries: [string, JsonSchemaProperty][],
): ParamGroupView {
  const ungrouped: [string, JsonSchemaProperty][] = [];
  const groups: ParamGroupView["groups"] = [];
  const byName = new Map<string, [string, JsonSchemaProperty][]>();
  for (const entry of entries) {
    const g = entry[1].group;
    if (!g) {
      ungrouped.push(entry);
      continue;
    }
    let bucket = byName.get(g);
    if (!bucket) {
      bucket = [];
      byName.set(g, bucket);
      groups.push({ name: g, entries: bucket });
    }
    bucket.push(entry);
  }
  return { ungrouped, groups };
}

/** 그룹 기본 펼침 규칙 — 현재 mode와 이름이 일치하는 그룹만 펼침.
 *  ("백테스트" 그룹은 mode=백테스트일 때만, "실험"은 항상 접힘) */
export function isGroupOpenByDefault(
  groupName: string,
  modeValue: unknown,
): boolean {
  return groupName === modeValue;
}
