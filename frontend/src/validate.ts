/**
 * 실행 전 그래프 검증 — 백엔드 호출 전에 무효 상태를 잡아 빨간 노드로 표시.
 *
 * 카테고리별 입력 수 invariant는 백엔드 `RegularNode`/`MetaNode` 베이스 클래스의
 * ClassVar(`min_inputs`/`max_inputs`)와 일치. 일치하지 않으면 사용자 혼란 위험.
 */

import type { Edge, Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import type { NodeCategory, NodeMeta } from "./types";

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

/** 노드 하나가 거래 평면이라 막히는지 — `mode` 기본값(백테스트)까지 백엔드와 일치. */
export function ownerOnlyNodeReason(
  nodeType: string,
  params: Record<string, unknown>,
  isOwner: boolean,
): string | null {
  if (nodeType !== "trade") return null;
  const raw = params["mode"];
  const mode = raw === undefined || raw === null || raw === "" ? "백테스트" : String(raw);
  return ownerOnlyModeReason(mode, isOwner);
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
