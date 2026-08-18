/** 헤더의 현재 사용자 표시 + 로그아웃 (이슈 13 E항).
 *
 *  역할 배지를 같이 보여 준다 — 소유자 전용 기능이 왜 비활성인지가 여기서
 *  설명되기 시작한다(이슈 15가 이 판정을 확장한다).
 */

import styles from "./AuthGate.module.css";
import { useAuth } from "./auth-context";

export function UserMenu() {
  const { user, onLogout } = useAuth();
  if (!user) return null;
  return (
    <span className={styles.user}>
      <span className={styles.userName}>{user.username}</span>
      <span className={styles.userRole}>{user.role === "owner" ? "소유자" : "멤버"}</span>
      <button type="button" className={styles.logout} onClick={onLogout} title="로그아웃">
        로그아웃
      </button>
    </span>
  );
}
