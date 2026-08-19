/** 조회 실패 한 줄 — **"실패"와 "없음"을 눈으로 가르는** 공용 표시 (감사 F-5·F-12·F-13).
 *
 *  전수 테스트가 같은 뿌리의 결함 셋을 냈다:
 *
 *  - `SettingsModal`: 백엔드가 죽으면 소유자 전용 `자동매매 알림` 섹션과
 *    Claude 상태줄이 **통째로 사라져** 멤버 화면과 구분되지 않았다 (F-5).
 *  - `RunHistoryModal`: `이력 로드 실패`와 `이 캔버스의 실행 기록이 없습니다.`를
 *    **동시에** 띄웠다 — 한 화면이 실패와 없음을 함께 주장했다 (F-12).
 *  - `AuthGate`: 서버가 죽은 채로 처음 들어가면 평범한 로그인 화면이었다 (F-13).
 *
 *  모두 "못 물어봤다"를 "없다"로 옮겨 적은 것이다. `AutotradeModal`이 이미
 *  모범 답안을 갖고 있었으므로(`⚠ … 조회 실패 — 값을 알 수 없습니다`) 그
 *  **문장과 생김새를 여기로 끌어올려** 모든 화면이 같은 말을 하게 한다.
 */

import type { ReactNode } from "react";

import styles from "./LoadFailure.module.css";

export interface LoadFailureProps {
  /** 무엇을 못 읽었는가 — `상태`, `활성 스펙`, `실행 이력`처럼 짧은 명사. */
  what: string;
  /** 원인 원문 (HTTP 502 등). 사용자가 그대로 복사해 물어볼 수 있게 숨기지 않는다. */
  message: string;
  /** 이 화면에서만 필요한 추가 안내·재시도 버튼. */
  children?: ReactNode;
}

export function LoadFailure({ what, message, children }: LoadFailureProps) {
  return (
    <p className={styles.failure} role="status">
      ⚠ {what} 조회 실패 — 값을 알 수 없습니다 (없다는 뜻이 아닙니다).
      <br />
      <span className={styles.failureDetail}>{message}</span>
      {children}
    </p>
  );
}
