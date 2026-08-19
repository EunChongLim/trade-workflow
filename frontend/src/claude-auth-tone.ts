/** 설정 → Claude 연결 상태 한 줄의 **톤 판정** (기능검증 D5).
 *
 *  컴포넌트에서 떼어 낸 이유는 둘이다: (1) 표시 규칙을 단위로 고정하고 싶었고,
 *  (2) 컴포넌트 파일이 값까지 내보내면 Fast Refresh가 깨진다(eslint 규칙).
 */

import type { ClaudeAuthStatus } from "./chat";

/** Claude 연결 상태 한 줄의 톤 — 이모지·색·머리말이 **같은 판정**을 따르게 (D5).
 *
 *  두 축을 구분한다:
 *  - `logged_in === false` → 자격 자체가 없다 (재로그인 필요)
 *  - `verified === false`  → 자격은 등록됐는데 **실호출이 401** (만료·무효)
 *    ↑ 여기가 사고 지점이었다. logged_in만 보면 ✅ 초록으로 찍혔다.
 *  - `verified === null`   → 아직 실호출로 확인하지 않음 = 모름(중립)
 */
export function authTone(status: ClaudeAuthStatus): {
  className: "authOk" | "authBad" | "authUnknown";
  icon: string;
  headline: string;
} {
  if (!status.logged_in) {
    return { className: "authBad", icon: "❌", headline: "로그인 안 됨" };
  }
  if (status.verified === false) {
    return { className: "authBad", icon: "❌", headline: "호출 실패" };
  }
  if (status.verified === true) {
    return { className: "authOk", icon: "✅", headline: "연결됨" };
  }
  // 실호출을 방금 하지는 않았지만 **이번 프로세스에서 401을 겪은 기억**이 있다
  // (백엔드 AuthFailureMemo). 싼 조회만으로는 만료를 알 수 없는 구멍을 메운다 —
  // 이걸 안 보면 만료 상태가 🔍 "미검증"(중립)으로 찍혀 다시 사고 지점이 된다.
  if (status.auth_failed === true) {
    return { className: "authBad", icon: "❌", headline: "인증 실패" };
  }
  return { className: "authUnknown", icon: "🔍", headline: "미검증" };
}
