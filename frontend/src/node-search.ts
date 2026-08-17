/** 노드 팔레트 검색 — 순수 필터 로직.
 *
 *  라이브러리 패널(sticky 검색창)과 캔버스 더블클릭 팝오버가 **같은 함수**를
 *  쓴다. 두 자리의 검색 결과가 갈라지지 않게 컴포넌트 밖으로 뺐다.
 *  (.scratch/product-benchmark/issues/02 B항)
 */

import type { NodeMeta } from "./types";

/** ``display_name``/``type``/``description`` 부분일치 (대소문자 무시). */
export function matchesQuery(node: NodeMeta, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (q === "") return true;
  return (
    node.display_name.toLowerCase().includes(q) ||
    node.type.toLowerCase().includes(q) ||
    (node.description ?? "").toLowerCase().includes(q)
  );
}

export function filterNodes(nodes: NodeMeta[], query: string): NodeMeta[] {
  const q = query.trim();
  if (q === "") return nodes;
  return nodes.filter((n) => matchesQuery(n, q));
}

export interface CategoryGroup {
  category: string;
  /** 검색어 통과 항목 (검색어 없으면 전부). */
  items: NodeMeta[];
  /** 필터 전 이 카테고리의 전체 개수 — 헤더 ``Filter (3/20)`` 표기용. */
  total: number;
}

/** 카테고리별로 묶되 **매칭 0건 섹션은 접는다**(결과에서 제외).
 *
 *  ``order``에 없는 카테고리는 뒤에 붙인다 — 백엔드가 새 카테고리를 먼저
 *  배포하면 그 노드가 팔레트에서 통째로 사라지던 사고(``liquidation``, A항)를
 *  **구조적으로** 차단한다. 프론트 상수 목록에 의존하는 탐지(테스트)는 손으로
 *  옮긴 사본이라 '추가' 방향을 못 잡으므로, 렌더 자체가 목록에 의존하지 않게 한다.
 */
export function groupNodesByCategory(
  nodes: NodeMeta[],
  query: string,
  order: readonly string[],
): CategoryGroup[] {
  const known = new Set(order);
  const extras = [
    ...new Set(nodes.map((n) => n.category).filter((c) => !known.has(c))),
  ].sort();
  const groups: CategoryGroup[] = [];
  for (const category of [...order, ...extras]) {
    const all = nodes.filter((n) => n.category === category);
    if (all.length === 0) continue;
    const items = filterNodes(all, query);
    if (items.length === 0) continue;
    groups.push({ category, items, total: all.length });
  }
  return groups;
}
