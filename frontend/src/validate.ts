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
