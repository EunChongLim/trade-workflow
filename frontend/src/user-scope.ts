/** 브라우저 저장소의 사용자 축 (이슈 14 E항).
 *
 *  ## 어떤 키에 사용자 축이 필요한가 — 판단과 근거
 *
 *  브라우저 저장소는 오리진 단위라 "다른 사람이 다른 브라우저를 쓰면" 자연히
 *  갈린다. 문제는 **같은 브라우저에서 사용자가 바뀌는 경우**다(로그아웃 후
 *  다른 계정 로그인). 그때 남으면 안 되는 것만 가른다:
 *
 *  | 키 | 저장소 | 가르는가 | 근거 |
 *  |---|---|---|---|
 *  | `swing-trader.draftCanvas` | local | **예** | 미저장 작업 데이터. A의 편집 중 캔버스가 B에게 보이면 안 된다 |
 *  | `swing-trader.selectedWorkspace` | local | **예** | 어느 캔버스를 열어 뒀는가. 이름만으로도 A의 작업이 B에게 샌다 |
 *  | `swing-trader.runResult` | session | **예** | 백테스트 결과 = 내 실행 산출물 |
 *  | `tradeMonitorState:{캔버스}` | IndexedDB | **예** | 거래 전량·일별 카운트 = 내 실행 산출물 |
 *  | `swing-trader.theme` | local | 아니오 | **브라우저 취향**이지 데이터가 아니다. 가르면 계정을 바꿀 때마다 눈부신 화면을 다시 만나는 불편만 생기고, 새는 정보는 없다 |
 *  | `swing-trader.panelLayout` | local | 아니오 | 같은 이유 — 패널 폭은 화면 크기의 함수지 사람의 비밀이 아니다 |
 *
 *  ## 왜 모듈 전역인가
 *
 *  저장소 유틸(`draft-canvas.ts`·`trade-monitor-state.ts`)은 React 밖의 순수
 *  모듈이라 컨텍스트를 못 받는다. `AuthGate`가 로그인 성공 시 여기에 사용자를
 *  심고, 그 직후 앱을 **사용자 id를 key로** 리마운트한다 — 그래서 스코프가
 *  바뀐 뒤에 읽는 순서가 보장된다.
 */

const SEP = "::";

/** 사용자 축을 붙이는 키들 — 로그아웃 정리 대상과 같은 목록이다. */
export const SCOPED_LOCAL_KEYS = [
  "swing-trader.draftCanvas",
  // 열려 있던 워크스페이스 이름 (감사 F-7). 드래프트와 같은 축의 작업 데이터다 —
  // A가 열어 둔 `user/전황-v3`이라는 **이름**만으로도 B에게 새는 정보가 있다.
  "swing-trader.selectedWorkspace",
] as const;
export const SCOPED_SESSION_KEYS = ["swing-trader.runResult"] as const;

let currentUserId: string | null = null;

export function setScopedUser(userId: string | null): void {
  currentUserId = userId;
}

export function scopedUser(): string | null {
  return currentUserId;
}

/** `base` → `base::{userId}`. 사용자를 모르면(로그인 전) 원래 키 그대로. */
export function scopedKey(base: string): string {
  return currentUserId === null ? base : `${base}${SEP}${currentUserId}`;
}

/** 어떤 사용자의 스코프 키인가 — 정리 루틴이 남의 것을 지우지 않게. */
export function keyBelongsTo(key: string, userId: string): boolean {
  return key.endsWith(`${SEP}${userId}`);
}

/** 로그아웃한 사용자의 브라우저 흔적을 지운다(동기 저장소 몫). */
export function clearScopedWebStorage(userId: string): void {
  const prev = currentUserId;
  currentUserId = userId;
  try {
    for (const base of SCOPED_LOCAL_KEYS) localStorage.removeItem(scopedKey(base));
    for (const base of SCOPED_SESSION_KEYS) sessionStorage.removeItem(scopedKey(base));
    // 사용자 축이 없던 시절(이슈 14 이전)의 키도 함께 치운다 — 한 번 지나가면
    // 다시는 안 생긴다. 남겨 두면 "로그인 전에 읽히는 남의 초안"이 된다.
    for (const base of SCOPED_LOCAL_KEYS) localStorage.removeItem(base);
    for (const base of SCOPED_SESSION_KEYS) sessionStorage.removeItem(base);
  } finally {
    currentUserId = prev;
  }
}

/** 그 사용자의 Trade Monitor 슬롯(IndexedDB)을 지운다. 실패는 조용히 무시. */
export async function clearScopedIdb(userId: string): Promise<void> {
  const { idbDelete, idbKeys } = await import("./idb");
  const keys = await idbKeys();
  await Promise.all(
    keys.filter((k) => keyBelongsTo(k, userId)).map((k) => idbDelete(k)),
  );
}

/** 로그아웃·사용자 전환 시의 단일 정리 창구. */
export function clearScopedStorage(userId: string): void {
  clearScopedWebStorage(userId);
  void clearScopedIdb(userId);
}
