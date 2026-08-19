/**
 * 실행 전 그래프 검증 — 백엔드 호출 전에 무효 상태를 잡아 빨간 노드로 표시.
 *
 * 카테고리별 입력 수 invariant는 백엔드 `RegularNode`/`MetaNode` 베이스 클래스의
 * ClassVar(`min_inputs`/`max_inputs`)와 일치. 일치하지 않으면 사용자 혼란 위험.
 */

import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import type { EdgeSpec, NodeCategory, NodeMeta, PipelineSpec } from "./types";

export interface ValidationIssue {
  nodeId: string;
  reason: string;
}

function expectedMinInputs(category: NodeCategory): number {
  if (category === "source") return 0;
  if (category === "combine") return 2;
  return 1; // filter, score, output, meta
}

function expectedMaxInputs(category: NodeCategory): number | null {
  if (category === "source") return 0;
  if (category === "combine" || category === "meta") return null;
  return 1; // filter, score, output
}

/** 우회(bypass) 금지 사유 — 허용 카테고리면 null.
 *
 *  백엔드 ``BYPASS_FORBIDDEN_CATEGORIES``(nodes/pipeline.py)의 미러.
 *  통과시킬 입력이 무엇인지 정의되지 않는 자리만 금지한다
 *  (.scratch/product-benchmark/issues/07 B항). UI 토글 비활성 사유
 *  툴팁과 실행 전 검증이 이 한 함수를 공유한다 — 이중 정의 금지. */
export function bypassBlockedReason(category: NodeCategory): string | null {
  switch (category) {
    case "source":
      return "입력이 없어 통과시킬 대상이 없습니다";
    case "combine":
      return "여러 입력 중 무엇을 통과시킬지 정의되지 않습니다";
    case "meta":
      return "하위 파이프라인 전체의 의미가 무너집니다";
    default:
      return null;
  }
}

export function isBypassAllowed(category: NodeCategory): boolean {
  return bypassBlockedReason(category) === null;
}

/** 주문을 내는 Trade 실행 모드 — 백엔드 `ORDER_PLACING_TRADE_MODES`
 *  (nodes/pipeline.py)의 미러. `백테스트`는 순수 시뮬레이션이라 여기 없다:
 *  분석 평면이고 **누구에게나 열려 있어야** 한다. */
export const ORDER_PLACING_TRADE_MODES = ["실테스트", "실운영"] as const;

/** Trade `mode` 하나에 대한 소유자 전용 사유 — 아니면 null.
 *
 *  파라미터 패널의 선택지 비활성 사유와 실행 전 검증이 이 한 함수를 공유한다
 *  (bypassBlockedReason과 같은 패턴 — 이중 정의 금지). 백엔드
 *  `format_owner_only_violations`와 사유가 같아야 사용자가 두 번 놀라지 않는다. */
export function ownerOnlyModeReason(mode: string, isOwner: boolean): string | null {
  if (isOwner) return null;
  if (!(ORDER_PLACING_TRADE_MODES as readonly string[]).includes(mode)) return null;
  return (
    `${mode}는 소유자 계정만 실행할 수 있습니다 — 증권 계좌는 소유자의 것 ` +
    "한 벌뿐입니다. mode를 백테스트로 바꾸면 그대로 실행됩니다."
  );
}

/** Trade 노드의 실행 모드 — 비어 있으면 백엔드 기본값(백테스트). */
export function tradeMode(params: Record<string, unknown>): string {
  const raw = params["mode"];
  return raw === undefined || raw === null || raw === "" ? "백테스트" : String(raw);
}

/** 노드 하나가 거래 평면이라 막히는지 — `mode` 기본값(백테스트)까지 백엔드와 일치. */
export function ownerOnlyNodeReason(
  nodeType: string,
  params: Record<string, unknown>,
  isOwner: boolean,
): string | null {
  if (nodeType !== "trade") return null;
  return ownerOnlyModeReason(tradeMode(params), isOwner);
}

/** 실테스트에서 **실제로 매도 주문을 내는** 파라미터들 — 백엔드
 *  `TradeParams.paper_exit_rules`의 미러.
 *
 *  `hold_days`는 여기 없다: 실테스트 청산은 `hold_days=None`을 하드코딩해
 *  넘긴다(KIS 잔고에 entry_date 없음). 백테스트가 hold_days를 청산 규칙으로
 *  인정하는 것과 갈리는 지점이다. */
export const PAPER_EXIT_RULE_KEYS = [
  "stop_loss_pct",
  "take_profit_pct",
  "account_stop_pct",
] as const;

/** 무인(실테스트) 경로가 **실행하지 않는** 역할 — 백엔드 `UNRUN_PAPER_ROLES` 미러. */
export const UNRUN_PAPER_ROLES = ["퇴출", "타점", "청산"] as const;

/** 역할 sub-pipeline 전용 노드 타입 — 백엔드 `ROLE_ONLY_NODE_TYPES` 미러.
 *  발굴 역할 안에 있으면 엔진 주입이 없어 빈 DataFrame만 나온다. */
export const ROLE_ONLY_NODE_TYPES = [
  "watchlist_source",
  "positions_source",
  "liquidation_signal",
] as const;

/** 실테스트 Trade 노드에 청산 경로가 없다 — 백엔드 `TradeParams._validate` 미러.
 *
 *  청산 규칙이 하나도 없으면 실테스트 매도 코드가 **한 번도 실행되지 않는다**.
 *  에러도 안 나고 주문만 쌓이므로, 백엔드가 거절하기 전에 여기서 먼저 알린다
 *  (dateRangeIssue와 같은 이유·같은 패턴). */
export function paperExitRuleReason(
  nodeType: string,
  params: Record<string, unknown>,
): string | null {
  if (nodeType !== "trade") return null;
  if (tradeMode(params) !== "실테스트") return null;
  const wired = PAPER_EXIT_RULE_KEYS.filter((k) => !isEmptyParamValue(params[k]));
  if (wired.length > 0) return null;
  return (
    "실테스트는 청산 규칙이 최소 1개 필요합니다 " +
    `(${PAPER_EXIT_RULE_KEYS.join(" / ")}) — 없으면 매도 경로가 한 번도 ` +
    "실행되지 않아 사기만 하고 팔지 않습니다. 청산 노드 배선은 실테스트에서 " +
    "실행되지 않아 대체가 되지 않고, hold_days는 실테스트 미사용입니다."
  );
}

/** 백테스트에서 **포지션을 닫는** 파라미터들 — 백엔드 `TradeParams._validate`
 *  (mode=백테스트 분기)의 미러.
 *
 *  실테스트(`PAPER_EXIT_RULE_KEYS`)와 **집합이 다르다**. 두 줄로 요약하면:
 *   - `hold_days`는 백테스트에만 있다 — 시뮬레이터는 entry_date를 알아 N일 뒤
 *     청산할 수 있지만, 실테스트는 KIS 잔고에 entry_date가 없어
 *     `hold_days=None`을 하드코딩해 넘긴다 (ADR 0005 개정 2026-05-19).
 *   - `account_stop_pct`는 실테스트에만 있다 — 백엔드의 백테스트 분기는
 *     계좌 차단기를 청산 규칙으로 세지 않는다(종목 청산 경로가 아니다).
 *
 *  베끼지 말고 확인할 것: backend `nodes/library/trade.py`의
 *  `TradeParams._validate` 백테스트 분기 조건이 정확히 이 셋이다. */
export const BACKTEST_EXIT_RULE_KEYS = [
  "hold_days",
  "stop_loss_pct",
  "take_profit_pct",
] as const;

/** 백테스트 Trade 노드에 청산 규칙이 하나도 없다 — 백엔드가 422로 거절한다.
 *
 *  프론트 게이트가 실테스트만 보던 시절(감사 F-11), 사용자는 실행 버튼을 누른
 *  뒤에야 pydantic 원문을 봤다:
 *  `validation: trade-1 (trade) 파라미터 오류: TradeParams(mode=백테스트):
 *   청산 규칙 최소 1개 …`. paperExitRuleReason과 같은 이유·같은 패턴으로
 *  같은 사실을 한 박자 먼저 말한다. */
export function backtestExitRuleReason(
  nodeType: string,
  params: Record<string, unknown>,
): string | null {
  if (nodeType !== "trade") return null;
  if (tradeMode(params) !== "백테스트") return null;
  const wired = BACKTEST_EXIT_RULE_KEYS.filter(
    (k) => !isEmptyParamValue(params[k]),
  );
  if (wired.length > 0) return null;
  return (
    "백테스트는 청산 규칙이 최소 1개 필요합니다 " +
    `(${BACKTEST_EXIT_RULE_KEYS.join(" / ")}) — 없으면 산 종목을 닫을 ` +
    "근거가 없어 시뮬레이션이 성립하지 않습니다. account_stop_pct는 계좌 " +
    "차단기라 종목 청산 규칙으로 세지 않습니다(실테스트와 갈리는 지점)."
  );
}

/** 백엔드 `EdgeSpec.target_port`(역할 포트). 캔버스가 만드는 스펙에는 아직
 *  실리지 않지만, 서버·AI가 만든 스펙을 그대로 받는 경로가 있어 읽기는 한다. */
type RoleAwareEdge = EdgeSpec & { target_port?: string | null };

function paperTradeNodeIds(spec: PipelineSpec): Set<string> {
  return new Set(
    spec.nodes
      .filter((n) => n.type === "trade" && tradeMode(n.params ?? {}) === "실테스트")
      .map((n) => n.id),
  );
}

function ancestorIds(spec: PipelineSpec, targets: Set<string>): Set<string> {
  const upstream = new Map<string, string[]>();
  for (const e of spec.edges) {
    const list = upstream.get(e.target);
    if (list) list.push(e.source);
    else upstream.set(e.target, [e.source]);
  }
  const seen = new Set<string>();
  const stack = [...targets].flatMap((t) => upstream.get(t) ?? []);
  while (stack.length > 0) {
    const id = stack.pop()!;
    if (seen.has(id)) continue;
    seen.add(id);
    stack.push(...(upstream.get(id) ?? []));
  }
  for (const t of targets) seen.delete(t);
  return seen;
}

/** 자동매매 **활성화 전** 안내 — 백엔드 `PUT /autotrade/active-spec` 가드의 미러.
 *
 *  활성화는 무인 데몬에 전략을 맡기는 단발 행위다. 백엔드가 422로 최종 차단하지만
 *  여기서 먼저 같은 사실을 보여 준다 — "활성화 눌렀는데 거절"보다 한 박자 빠르게.
 *  두 가지를 본다:
 *   1. 청산 경로 없음 → 사기만 하고 절대 팔지 않는 봇
 *   2. 실행되지 않는 역할 배선(타점·퇴출·청산) → **검증한 것과 다른 전략**이 돈다
 *      (실테스트는 발굴 역할 하나만 실행한다) */
export function autotradeActivationIssues(spec: PipelineSpec): string[] {
  const paperIds = paperTradeNodeIds(spec);
  if (paperIds.size === 0) return [];

  const issues: string[] = [];
  for (const n of spec.nodes) {
    if (!paperIds.has(n.id)) continue;
    const reason = paperExitRuleReason(n.type, n.params ?? {});
    if (reason) issues.push(`[${n.id}] ${reason}`);
  }

  const typeById = new Map(spec.nodes.map((n) => [n.id, n.type]));
  const flagged = new Map<string, string>();
  for (const e of spec.edges as RoleAwareEdge[]) {
    const port = e.target_port;
    if (!port || !paperIds.has(e.target)) continue;
    if (!(UNRUN_PAPER_ROLES as readonly string[]).includes(port)) continue;
    flagged.set(e.source, `${e.source}(${typeById.get(e.source) ?? "?"}, ${port} 역할)`);
  }
  for (const id of ancestorIds(spec, paperIds)) {
    if (flagged.has(id)) continue;
    const type = typeById.get(id);
    if (type && (ROLE_ONLY_NODE_TYPES as readonly string[]).includes(type)) {
      flagged.set(id, `${id}(${type}, 역할 전용 노드)`);
    }
  }
  if (flagged.size > 0) {
    issues.push(
      "무인(실테스트) 경로는 발굴 역할만 실행합니다 — 다음 배선은 실행되지 " +
        `않고 조용히 무시됩니다: ${[...flagged.values()].join(", ")}. ` +
        "백테스트로 검증한 타점·퇴출·청산이 계좌에서는 돌지 않으므로 활성화할 " +
        "수 없습니다. 청산은 Trade 노드의 stop_loss_pct·take_profit_pct·" +
        "account_stop_pct 파라미터로 배선하세요.",
    );
  }
  return issues;
}

/** 필수 파라미터 "비어 있음" 판정 — validatePipelineForRun과 ParameterPanel
 *  필수 표식이 공유하는 단일 기준. 0/false/빈 배열은 유효한 값. */
export function isEmptyParamValue(v: unknown): boolean {
  return v === undefined || v === null || v === "";
}

/** 기간 파라미터 쌍의 역전 검사 — `end_date < start_date`.
 *
 *  백엔드 `TradeParams`/`BacktestParams`의 model_validator 미러.
 *  거기서만 잡히면 사용자는 **긴 백테스트를 실행한 뒤에야** pydantic
 *  덤프를 보게 된다. 실행 전에 해당 노드를 빨갛게 만드는 편이 낫다.
 *
 *  날짜는 `YYYY-MM-DD` 고정폭이라 문자열 비교 = 시간순 비교다
 *  (Date 파싱 없이 타임존 함정도 피한다). 둘 중 하나라도 비어 있으면
 *  "필수 파라미터 누락" 검사가 따로 처리하므로 여기선 건너뛴다. */
export function dateRangeIssue(params: Record<string, unknown>): string | null {
  const start = params["start_date"];
  const end = params["end_date"];
  if (typeof start !== "string" || typeof end !== "string") return null;
  if (start === "" || end === "") return null;
  if (end >= start) return null;
  return `기간이 거꾸로입니다 — 시작 ${start} → 종료 ${end}`;
}

/** 연결 드래그 시점 차단 (React Flow isValidConnection) — 싼 구조 검사만.
 *
 *  max_inputs=1 카테고리(filter/score/output)의 중복 입력, 중복 엣지,
 *  자기 루프를 드롭 전에 거부한다. min 미달은 차단하지 않는다(편집 중
 *  미완성은 정상 상태). 판정 기준은 validatePipelineForRun과 같은
 *  expectedMaxInputs를 공유 — 이중 정의 금지 (.scratch/streamsets-ux/issues/02).
 */
export function isConnectionAllowed(
  candidate: { source: string | null; target: string | null },
  nodes: Node[],
  edges: Edge[],
): boolean {
  const { source, target } = candidate;
  if (!source || !target || source === target) return false;
  const targetNode = nodes.find((n) => n.id === target);
  if (!targetNode) return false;
  // 같은 source→target 중복 엣지는 정보가 없다 — 항상 거부.
  if (edges.some((e) => e.source === source && e.target === target)) return false;
  const category = (targetNode.data as CanvasNodeData).category;
  const max = expectedMaxInputs(category);
  if (max === null) return true;
  const incoming = edges.filter((e) => e.target === target).length;
  return incoming < max;
}

export function validatePipelineForRun(
  nodes: Node[],
  edges: Edge[],
  library: NodeMeta[],
  /** 현재 사용자가 소유자인가 (이슈 15 C항).
   *
   *  기본값이 `true`인 것은 **의도된 fail-open**이다. 이 함수는 조기 안내이고
   *  최종 방어선은 백엔드(`/pipeline/run` 403 · `/ws/pipeline/run` fatal ·
   *  TradeNode 자신)다. 여기서 기본을 `false`로 두면 이 인자를 잊은 호출
   *  하나가 **소유자의 실테스트를 막는** 반대 방향 사고를 낸다. */
  { isOwner = true }: { isOwner?: boolean } = {},
): ValidationIssue[] {
  const libByType = new Map(library.map((m) => [m.type, m]));
  const incomingCount = new Map<string, number>();
  for (const e of edges) {
    incomingCount.set(e.target, (incomingCount.get(e.target) ?? 0) + 1);
  }

  const issues: ValidationIssue[] = [];
  for (const node of nodes) {
    const data = node.data as CanvasNodeData;
    const meta = libByType.get(data.type);
    if (!meta) {
      issues.push({ nodeId: node.id, reason: `알 수 없는 노드 타입: ${data.type}` });
      continue;
    }

    // 우회 금지 카테고리를 우회로 표시한 스펙은 실행 자체를 막는다 —
    // 백엔드도 422로 거부하므로 여기서 사유를 먼저 보여 준다.
    if (data.disabled) {
      const blocked = bypassBlockedReason(data.category);
      if (blocked) {
        issues.push({
          nodeId: node.id,
          reason: `우회할 수 없는 노드입니다 — ${blocked}`,
        });
        continue;
      }
    }

    // 거래 평면 — 백엔드가 실행 전에 403으로 끊는 자리다. 여기서 먼저
    // 빨간 노드로 만들어 "실행 눌렀는데 거절"보다 한 박자 빠르게 알린다.
    const ownerOnly = ownerOnlyNodeReason(data.type, data.params, isOwner);
    if (ownerOnly) {
      issues.push({ nodeId: node.id, reason: ownerOnly });
      continue;
    }

    // 실테스트 청산 경로 — 백엔드 TradeParams가 노드 생성 시점에 거절한다.
    // 거기서만 잡히면 사용자는 "실행 눌렀는데 pydantic 덤프"를 보게 되고,
    // 무인 경로에서는 15:40 스케줄러 스레드가 조용히 죽는다.
    const noExit = paperExitRuleReason(data.type, data.params);
    if (noExit) {
      issues.push({ nodeId: node.id, reason: noExit });
      continue;
    }

    // 백테스트 청산 경로 — 같은 TradeParams가 백테스트 분기에서 거절하는 자리.
    // 여기가 비어 있던 동안(감사 F-11) 프론트 게이트는 통과하고 백엔드 422
    // 원문만 남았다. 규칙 집합이 실테스트와 다르다(hold_days 인정).
    const noBacktestExit = backtestExitRuleReason(data.type, data.params);
    if (noBacktestExit) {
      issues.push({ nodeId: node.id, reason: noBacktestExit });
      continue;
    }

    const inDeg = incomingCount.get(node.id) ?? 0;
    const min = expectedMinInputs(data.category);
    const max = expectedMaxInputs(data.category);
    if (inDeg < min) {
      issues.push({
        nodeId: node.id,
        reason: min === 1 ? "입력 연결 필요" : `입력 ${min}개 필요 (현재 ${inDeg}개)`,
      });
      continue;
    }
    if (max !== null && inDeg > max) {
      issues.push({
        nodeId: node.id,
        reason: `입력 최대 ${max}개 (현재 ${inDeg}개)`,
      });
      continue;
    }

    const required = meta.params_schema.required ?? [];
    const missing = required.filter((key) => isEmptyParamValue(data.params[key]));
    if (missing.length > 0) {
      issues.push({
        nodeId: node.id,
        reason: `필수 파라미터 누락: ${missing.join(", ")}`,
      });
      continue;
    }

    const badRange = dateRangeIssue(data.params);
    if (badRange) {
      issues.push({ nodeId: node.id, reason: badRange });
    }
  }

  // 사이클 검출 — 백엔드 _topological_sort의 미러 (안정 invariant).
  // Kahn 알고리즘으로 in-degree 0을 벗겨내고, 남은 노드 = 사이클 참여자.
  const nodeIds = new Set(nodes.map((n) => n.id));
  const inDeg = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const id of nodeIds) {
    inDeg.set(id, 0);
    adj.set(id, []);
  }
  for (const e of edges) {
    if (!nodeIds.has(e.source) || !nodeIds.has(e.target)) continue;
    inDeg.set(e.target, (inDeg.get(e.target) ?? 0) + 1);
    adj.get(e.source)!.push(e.target);
  }
  const queue = [...nodeIds].filter((id) => inDeg.get(id) === 0);
  const peeled = new Set<string>();
  while (queue.length > 0) {
    const cur = queue.shift()!;
    peeled.add(cur);
    for (const next of adj.get(cur) ?? []) {
      const d = inDeg.get(next)! - 1;
      inDeg.set(next, d);
      if (d === 0) queue.push(next);
    }
  }
  for (const id of nodeIds) {
    if (!peeled.has(id)) {
      issues.push({
        nodeId: id,
        reason: "순환 연결 — 파이프라인은 비순환(DAG)이어야 합니다",
      });
    }
  }
  return issues;
}
