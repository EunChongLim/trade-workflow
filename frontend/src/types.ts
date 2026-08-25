// 백엔드 API 타입 — backend/swing_trader/{nodes,api}와 1:1 매핑.

import type { NodeCategoryName } from "./node-categories";

/** 카테고리 목록의 단일 출처는 node-categories.ts (팔레트 순서·라벨·색과 공유). */
export type NodeCategory = NodeCategoryName;

export interface NodeMeta {
  type: string;
  category: NodeCategory;
  display_name: string;
  /** 노드 역할 설명 (백엔드 클래스 docstring). 없으면 빈 문자열. */
  description: string;
  params_schema: JsonSchema;
  /** 지원 봉 단위 (ADR 0013). 예: ["D"] = 일봉 전용. 구버전 응답 대비 optional. */
  timeframes?: string[];
  /** 읽는 데이터의 봉 단위 (ADR 0014 S4): "execution"(실행 봉) / "D"(항상
   *  일봉) / "none"(시세 무관). period류 파라미터의 단위를 결정한다. */
  data_timeframe?: string;
}

export interface NodeSpec {
  id: string;
  type: string;
  params?: Record<string, unknown>;
  /** 우회(bypass) — 실행 시 상류 입력을 그대로 통과시킨다(노드 미실행).
   *  백엔드 ``NodeSpec.disabled``(기본 false)와 1:1. 우회가 아닌 노드는
   *  키 자체를 싣지 않아 기존 스펙과 형태가 같다
   *  (.scratch/product-benchmark/issues/07). */
  disabled?: boolean;
}

export interface EdgeSpec {
  source: string;
  target: string;
  /** 메타노드 진입 엣지의 역할 포트 (발굴/퇴출/타점/청산). 없음 = 발굴.
   *  캔버스는 React Flow targetHandle과 왕복 매핑한다 (ADR 0008/0013). */
  target_port?: string;
}

/** 백엔드 RoleName Literal과 1:1 — targetHandle → target_port 직렬화 화이트리스트. */
export const ROLE_PORTS = ["발굴", "퇴출", "타점", "청산"] as const;

/** 백엔드 TIMEFRAME_LABELS와 1:1 — 배지·카탈로그 표시용. */
export const TIMEFRAME_LABELS: Record<string, string> = {
  D: "일봉",
  "60m": "60분봉",
  "30m": "30분봉",
  "15m": "15분봉",
  "5m": "5분봉",
};

/** 백엔드 SUPPORTED_TIMEFRAMES와 1:1 — 셀렉터에 노출할 실행 가능 봉 단위.
 *  미지원 값은 서버 검증이 거부하므로 여기서부터 고를 수 없어야 정직하다. */
export const SUPPORTED_TIMEFRAMES = ["D", "15m"] as const;

export interface PipelineSpec {
  nodes: NodeSpec[];
  edges: EdgeSpec[];
  /** ISO date (YYYY-MM-DD). Live 모드는 생략 — 백엔드가 ``date.today()`` 사용. */
  reference_time?: string;
  /** 실행 봉 단위 (ADR 0013). 생략 = "D"(일봉). 기본값이면 키를 생략해
   *  기존 스펙과 바이트 동일을 유지한다 (disabled 규약과 동일). */
  timeframe?: string;
}

export interface PipelineResult {
  node_results: Record<string, Record<string, unknown>[]>;
  terminal_node_ids: string[];
}

// 자동매매 (S5) — backend/api/autotrade.py와 1:1.
export interface AutotradeStatus {
  active: boolean;
  stopped: boolean;
  stopped_reason: string | null;
  /** S3 원장 파생 — 마지막 처리 거래일 (ISO YYYY-MM-DD) 또는 null. */
  last_processed_trade_day: string | null;
  has_active_spec: boolean;
  /** 활성화한 캔버스 키(라벨) — `null` = **이름을 모른다**. 스펙이 없다는
   *  뜻이 아니다(그 답은 `has_active_spec`이 갖는다). 이름을 받기 전에
   *  활성화된 스펙이나 이름 없는 초안 캔버스가 여기 해당한다. */
  active_spec_key: string | null;
  /** 그 이름의 캔버스를 **언제 찍은 사본**인가 (ISO). 활성화 뒤 캔버스를
   *  고치면 이름은 그대로고 도는 것은 이 시각의 사본이다. */
  active_spec_activated_at: string | null;
}

/** "최근 주문 시도" — S3 원장 의도(거부 포함, submit_status). 체결 아님. */
export interface RecentOrder {
  trade_date: string;
  ticker: string;
  side: string;
  ordered_qty: number;
  kis_order_no: string;
  submit_status: string;
  recorded_at: string;
}

/** "최근 체결" — KIS 당일 체결조회 실제 체결(가격·수량). 실행 진실. */
export interface RecentFill {
  order_no: string;
  ticker: string;
  side: string;
  filled_qty: number;
  avg_price: number;
  time: string;
}

/** "모의 잔고" — KIS inquire_balance 현 보유. 포지션 진실. */
export interface PaperBalanceItem {
  ticker: string;
  qty: number;
  avg_price: number;
}

/** KIS 의존 패널 봉투 — 미연결(KIS_TRADE_* 미설정)이면 connected=false. */
export interface KisItemsEnvelope<T> {
  kis_connected: boolean;
  items: T[];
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

/** Trade 노드 라이브 모니터링용 행 — 백엔드 ADR 0005 §sizing 라이브 피드. */
export interface TradeRow {
  action: "진입" | "청산" | "진입_skip";
  ticker: string;
  name?: string | null;
  date: string;
  price: number;
  qty: number;
  reason?: string | null;
}

/** Trade Monitor "노드 카운트" 탭 — 그 영업일 sub-pipeline 노드별 통과 행 수. */
export interface DailyNodeCountsEntry {
  date: string;
  items: { node_id: string; count: number }[];
}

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
      /** Trade 라이브 모니터링 — 마지막 emit 이후 *새로 발생한* 거래(들).
       *  cumulative 아님(프론트가 누적). 없으면 거래 발생 안 한 tick. */
      partial_trades?: TradeRow[];
      /** Trade Monitor "노드 카운트" 탭 — 그 영업일 sub-pipeline 노드별
       *  통과 행 수. 한 영업일 1 entry. cumulative 아님(프론트 누적). */
      daily_node_counts?: DailyNodeCountsEntry[];
    }
  | { type: "error"; node_id: string; message: string }
  /** 노드 미실행 보고. ``reason``으로 사유를 구분한다 —
   *  ``meta_only``=메타-전용 상류(ADR 0001 2026-05-17),
   *  ``bypassed``=사용자가 우회로 끈 노드(이슈 07). 옛 백엔드는 reason 없음. */
  | { type: "skipped"; node_id: string; reason?: "meta_only" | "bypassed" }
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
  type?: "string" | "integer" | "number" | "boolean" | "array" | "object" | "null";
  /** pydantic v2 string format — date 필드는 "date" (날짜 선택 입력 렌더). */
  format?: string;
  title?: string;
  description?: string;
  default?: unknown;
  minimum?: number;
  maximum?: number;
  enum?: unknown[];
  items?: JsonSchemaProperty;
  /** ``dict[str, T]`` 패턴 — value 타입 스키마 (pydantic v2 emit). */
  additionalProperties?: JsonSchemaProperty;
  anyOf?: JsonSchemaProperty[];
  minItems?: number;
  minLength?: number;
  /** UI 점진적 공개 그룹 힌트 — 백엔드 json_schema_extra (예: "백테스트", "실험").
   *  현재 mode와 무관한 그룹은 ParameterPanel에서 기본 접힘. */
  group?: string;
}
