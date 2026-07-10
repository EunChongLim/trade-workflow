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

/** 필수 파라미터 "비어 있음" 판정 — validatePipelineForRun과 ParameterPanel
 *  필수 표식이 공유하는 단일 기준. 0/false/빈 배열은 유효한 값. */
export function isEmptyParamValue(v: unknown): boolean {
  return v === undefined || v === null || v === "";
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
