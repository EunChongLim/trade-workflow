/** 두 런의 스펙 스냅샷 diff (.scratch/product-benchmark/issues/08 B-5).
 *
 *  "A35 on/off", "손절 3 vs 5" — 이 저장소의 모든 결론이 두 런의 대조였고
 *  그 대조는 전부 사람 머릿속에서 이뤄졌다. **이 두 런이 정확히 무엇이
 *  달랐나**를 기억이 아니라 스냅샷 데이터가 말하게 하는 것이 재현성의 실체다.
 *
 *  순수 함수 — 렌더·라벨 해석(display_name)은 뷰가 맡고, 여기서는 스냅샷에
 *  실제로 적힌 사실(id·type·params·disabled·edges)만 다룬다.
 */

export interface SpecNodeSnapshot {
  id: string;
  type: string;
  params?: Record<string, unknown> | null;
  /** 우회(bypass, 이슈 07). 키 없음 = 활성 — 옛 스냅샷과 완전 하위호환. */
  disabled?: boolean;
}

export interface SpecEdgeSnapshot {
  source: string;
  target: string;
  /** 역할 포트(발굴/청산 등) — Trade 노드처럼 같은 두 노드 사이에 역할이
   *  다른 연결이 있을 수 있다. 백엔드 `spec_fingerprint`·`run_compare.py`가
   *  이미 이 필드로 "같은 연결인가"를 가른다 — 여기서 빠지면 역할 재배선이
   *  화면 diff에는 안 잡히는 간극이 생긴다 (이전 이슈의 지적, 정정됨). */
  target_port?: string | null;
}

export interface SpecSnapshot {
  nodes: SpecNodeSnapshot[];
  edges: SpecEdgeSnapshot[];
}

export type SpecDiffEntry =
  | { kind: "node-added"; nodeId: string; nodeType: string }
  | { kind: "node-removed"; nodeId: string; nodeType: string }
  | {
      kind: "param-changed";
      nodeId: string;
      nodeType: string;
      param: string;
      before: unknown;
      after: unknown;
    }
  | {
      kind: "bypass-changed";
      nodeId: string;
      nodeType: string;
      before: boolean;
      after: boolean;
    }
  | {
      kind: "edge-added";
      source: string;
      target: string;
      target_port?: string | null;
    }
  | {
      kind: "edge-removed";
      source: string;
      target: string;
      target_port?: string | null;
    };

export interface SpecDiff {
  /** 차이 0건 — "기간 또는 데이터만 다르다"고 말할 수 있는 상태. */
  identical: boolean;
  entries: SpecDiffEntry[];
}

/** 깊은 값 비교 — 파라미터는 배열(`sizes: ["large","mid"]`)·dict가 흔하다.
 *  JSON.stringify는 키 순서에 흔들려서 잡음 차이를 만들므로 직접 비교한다. */
function sameValue(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((v, i) => sameValue(v, b[i]));
  }
  if (
    a !== null &&
    b !== null &&
    typeof a === "object" &&
    typeof b === "object" &&
    !Array.isArray(a) &&
    !Array.isArray(b)
  ) {
    const ra = a as Record<string, unknown>;
    const rb = b as Record<string, unknown>;
    const keys = new Set([...Object.keys(ra), ...Object.keys(rb)]);
    return [...keys].every((k) => sameValue(ra[k], rb[k]));
  }
  return false;
}

function paramsOf(n: SpecNodeSnapshot): Record<string, unknown> {
  return n.params ?? {};
}

function isBypassed(n: SpecNodeSnapshot): boolean {
  return n.disabled === true;
}

/** A 노드 → B 노드 짝짓기.
 *
 *  1순위는 **id** — 같은 캔버스를 두 번 돌린 런은 id가 그대로다.
 *  다만 노드를 지웠다 다시 놓으면 id만 새로 생기는데, 그때 "추가 + 삭제"로
 *  보고하면 정작 바뀐 파라미터가 묻힌다. 그래서 남은 노드는 **타입이 양쪽에
 *  하나씩일 때만** 짝짓는다 — 같은 타입이 여럿이면 어느 것과 어느 것이 짝인지
 *  스냅샷만으로는 알 수 없으므로 추측하지 않고 추가/삭제로 정직하게 남긴다.
 */
function matchNodes(
  a: SpecNodeSnapshot[],
  b: SpecNodeSnapshot[],
): Map<SpecNodeSnapshot, SpecNodeSnapshot> {
  const pairs = new Map<SpecNodeSnapshot, SpecNodeSnapshot>();
  const bById = new Map(b.map((n) => [n.id, n]));
  const usedB = new Set<SpecNodeSnapshot>();

  for (const an of a) {
    const bn = bById.get(an.id);
    if (bn && bn.type === an.type) {
      pairs.set(an, bn);
      usedB.add(bn);
    }
  }

  const leftA = a.filter((n) => !pairs.has(n));
  const leftB = b.filter((n) => !usedB.has(n));
  const countByType = (nodes: SpecNodeSnapshot[], type: string) =>
    nodes.filter((n) => n.type === type).length;
  for (const an of leftA) {
    if (countByType(leftA, an.type) !== 1) continue;
    if (countByType(leftB, an.type) !== 1) continue;
    const bn = leftB.find((n) => n.type === an.type)!;
    pairs.set(an, bn);
    usedB.add(bn);
  }
  return pairs;
}

export function diffPipelineSpecs(a: SpecSnapshot, b: SpecSnapshot): SpecDiff {
  const pairs = matchNodes(a.nodes, b.nodes);
  const matchedB = new Set(pairs.values());

  const added: SpecDiffEntry[] = b.nodes
    .filter((n) => !matchedB.has(n))
    .map((n) => ({ kind: "node-added", nodeId: n.id, nodeType: n.type }));
  const removed: SpecDiffEntry[] = a.nodes
    .filter((n) => !pairs.has(n))
    .map((n) => ({ kind: "node-removed", nodeId: n.id, nodeType: n.type }));

  const paramChanges: SpecDiffEntry[] = [];
  const bypassChanges: SpecDiffEntry[] = [];
  for (const [an, bn] of pairs) {
    const pa = paramsOf(an);
    const pb = paramsOf(bn);
    const keys = [...new Set([...Object.keys(pa), ...Object.keys(pb)])].sort();
    for (const key of keys) {
      if (sameValue(pa[key], pb[key])) continue;
      paramChanges.push({
        kind: "param-changed",
        // 라벨·식별은 A 기준 — 짝지어진 이상 "같은 노드"로 읽는다.
        nodeId: an.id,
        nodeType: an.type,
        param: key,
        before: pa[key],
        after: pb[key],
      });
    }
    if (isBypassed(an) !== isBypassed(bn)) {
      bypassChanges.push({
        kind: "bypass-changed",
        nodeId: an.id,
        nodeType: an.type,
        before: isBypassed(an),
        after: isBypassed(bn),
      });
    }
  }

  // 엣지는 **집합** 비교 — 배열 순서는 캔버스 조작 흔적일 뿐 실행 의미가 없다.
  // 짝짓기로 id가 다른 노드는 A쪽 id로 정규화해야 "같은 연결"이 어긋나지 않는다.
  const bIdToA = new Map<string, string>();
  for (const [an, bn] of pairs) bIdToA.set(bn.id, an.id);
  // 역할 포트 정규화 — 백엔드 `_edge_key`(run_compare.py)와 같은 규칙:
  // 없음/null/빈 문자열을 전부 ""로 모은다. 이 필드를 빼면 발굴↔청산처럼
  // 포트만 바뀐 재배선(전략이 달라지는 변화)이 "같은 연결"로 묻힌다.
  const portOf = (e: SpecEdgeSnapshot) => e.target_port ?? "";
  // 키 구분자는 **id에 절대 나올 수 없어야** 한다. `a->b`+`c`와 `a`+`b->c`가
  // 같은 문자열이 되면 서로 다른 두 엣지가 하나로 묻힌다 — 워크스페이스 JSON·
  // 수기 편집 스펙의 id는 임의 문자열이라 이론상 가능하다. JSON.stringify는
  // 텍스트 안전(NUL 같은 제어문자 없음)하면서 충돌이 불가능하다.
  const key = (e: SpecEdgeSnapshot) =>
    JSON.stringify([e.source, e.target, portOf(e)]);
  const aEdges = new Map(a.edges.map((e) => [key(e), e]));
  const bEdges = new Map(
    b.edges.map((e) => {
      const norm = {
        source: bIdToA.get(e.source) ?? e.source,
        target: bIdToA.get(e.target) ?? e.target,
        target_port: e.target_port,
      };
      return [key(norm), norm];
    }),
  );
  const edgeAdded: SpecDiffEntry[] = [...bEdges]
    .filter(([k]) => !aEdges.has(k))
    .map(([, e]) => ({
      kind: "edge-added",
      source: e.source,
      target: e.target,
      target_port: e.target_port,
    }));
  const edgeRemoved: SpecDiffEntry[] = [...aEdges]
    .filter(([k]) => !bEdges.has(k))
    .map(([, e]) => ({
      kind: "edge-removed",
      source: e.source,
      target: e.target,
      target_port: e.target_port,
    }));

  const entries = [
    ...added,
    ...removed,
    ...paramChanges,
    ...bypassChanges,
    ...edgeAdded,
    ...edgeRemoved,
  ];
  return { identical: entries.length === 0, entries };
}
