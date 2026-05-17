// 백엔드 API 타입 — backend/swing_trader/{nodes,api}와 1:1 매핑.

export type NodeCategory =
  | "source"
  | "filter"
  | "score"
  | "combine"
  | "output"
  | "meta";

export interface NodeMeta {
  type: string;
  category: NodeCategory;
  display_name: string;
  /** 노드 역할 설명 (백엔드 클래스 docstring). 없으면 빈 문자열. */
  description: string;
  params_schema: JsonSchema;
}

export interface NodeSpec {
  id: string;
  type: string;
  params?: Record<string, unknown>;
}

export interface EdgeSpec {
  source: string;
  target: string;
}

export interface PipelineSpec {
  nodes: NodeSpec[];
  edges: EdgeSpec[];
  /** ISO date (YYYY-MM-DD). Live 모드는 생략 — 백엔드가 ``date.today()`` 사용. */
  reference_time?: string;
}

export interface PipelineResult {
  node_results: Record<string, Record<string, unknown>[]>;
  terminal_node_ids: string[];
}

export interface ApiError {
  detail: string;
  node_id?: string;
  node_type?: string;
}

export type NodeRunStatus =
  | "pending"
  | "running"
  | "done"
  | "error"
  | "cancelled"
  | "skipped";

export type PipelineRunEvent =
  | { type: "started"; node_id: string; node_type: string }
  | {
      type: "finished";
      node_id: string;
      /** 실행 중에도 미리볼 수 있도록 그 노드의 결과 rows 동봉. */
      rows: Record<string, unknown>[];
    }
  | {
      /** 노드 내부 종목 단위 진행 (DataSource 종목 루프). 스로틀됨. */
      type: "node_progress";
      node_id: string;
      done: number;
      total: number;
      label?: string | null;
      /** 진행 단위 — 기본 "종목", 백테스트 일자 루프는 "일" (ADR 0001). */
      unit?: string;
    }
  | { type: "error"; node_id: string; message: string }
  /** 메타-전용 상류 — top-level 실행 생략 (ADR 0001 2026-05-17 추가). */
  | { type: "skipped"; node_id: string }
  | { type: "cancelled"; node_id?: string; message?: string }
  | { type: "done"; result: PipelineResult }
  | { type: "fatal"; message: string; node_id?: string; node_type?: string };

// Pydantic v2 model_json_schema의 최소 사용 형태.
export interface JsonSchema {
  type?: string;
  title?: string;
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
  $defs?: Record<string, JsonSchema>;
}

export interface JsonSchemaProperty {
  type?: "string" | "integer" | "number" | "boolean" | "array" | "null";
  /** pydantic v2 string format — date 필드는 "date" (날짜 선택 입력 렌더). */
  format?: string;
  title?: string;
  description?: string;
  default?: unknown;
  minimum?: number;
  maximum?: number;
  enum?: unknown[];
  items?: JsonSchemaProperty;
  anyOf?: JsonSchemaProperty[];
  minItems?: number;
  minLength?: number;
}
