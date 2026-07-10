/** 캔버스 그래프 유틸 — React Flow 컴포넌트와 분리된 순수 로직. */

/** 현재 그래프에서 미사용인 다음 노드 ID를 반환한다.
 *
 *  모듈 전역 카운터(페이지 로드마다 0 리셋)는 draft/워크스페이스 복원 후
 *  같은 타입 추가 시 기존 ID와 충돌했다 — 기존 ID의 최대 suffix+1로 대체
 *  (.scratch/streamsets-ux/issues/02).
 */
export function nextNodeId(type: string, existingIds: Iterable<string>): string {
  const prefix = `${type}-`;
  let max = 0;
  for (const id of existingIds) {
    if (!id.startsWith(prefix)) continue;
    const suffix = id.slice(prefix.length);
    if (!/^\d+$/.test(suffix)) continue;
    const n = parseInt(suffix, 10);
    if (n > max) max = n;
  }
  return `${type}-${max + 1}`;
}
