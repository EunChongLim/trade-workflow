// 백엔드 API 타입 — backend/swing_trader/{nodes,api}와 1:1 매핑.

export type NodeCategory =
  | "source"
  | "filter"
  | "score"
  | "combine"
  | "output";

export interface NodeMeta {
  type: string;
  category: NodeCategory;
  display_name: string;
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
