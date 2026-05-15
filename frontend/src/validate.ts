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
    const missing = required.filter((key) => {
      const v = data.params[key];
      return v === undefined || v === null || v === "";
    });
    if (missing.length > 0) {
      issues.push({
        nodeId: node.id,
        reason: `필수 파라미터 누락: ${missing.join(", ")}`,
      });
    }
  }
  return issues;
}
