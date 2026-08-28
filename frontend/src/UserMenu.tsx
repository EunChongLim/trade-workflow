/** 헤더의 현재 사용자 표시 + 로그아웃 (이슈 13 E항) + 본인 비밀번호 변경.
 *
 *  역할 배지를 같이 보여 준다 — 소유자 전용 기능이 왜 비활성인지가 여기서
 *  설명되기 시작한다(이슈 15가 이 판정을 확장한다).
 *
 *  비밀번호 변경 모달은 열릴 때 마운트된다(`{open && …}`) — 닫았다 다시 열면
 *  이전 입력·에러가 남지 않는다. 크롬(Esc·포커스 트랩·전역 단축키 잠금)은
 *  useModalChrome 한 벌(F-3·F-4).
 */

import { useRef, useState } from "react";

import styles from "./AuthGate.module.css";
import { changeMyPassword } from "./auth";
import { useAuth } from "./auth-context";
import { useModalChrome } from "./modal-chrome";

function PasswordModal({ onClose }: { onClose: () => void }) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useModalChrome({ open: true, onClose, dialogRef });

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (next !== confirm) {
      setError("새 비밀번호 확인이 일치하지 않습니다.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await changeMyPassword(current, next);
      // 성공 — 서버 계약: 다른 기기 세션은 폐기, 본인 세션은 쿠키로 재발급됨.
      setDone(true);
      setCurrent("");
      setNext("");
      setConfirm("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.overlay} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className={styles.card}
        role="dialog"
        aria-modal="true"
        aria-label="비밀번호 변경"
        onClick={(e) => e.stopPropagation()}
      >
        <form className={styles.form} onSubmit={handleSubmit}>
          <h2 className={styles.title}>비밀번호 변경</h2>
          {done ? (
            <>
              <p className={styles.notice}>
                변경되었습니다. 다른 기기의 로그인은 모두 해제되었고, 이 기기는
                그대로 로그인 상태입니다.
              </p>
              <button type="button" className={styles.submit} onClick={onClose}>
                닫기
              </button>
            </>
          ) : (
            <>
              <div className={styles.field}>
                <label className={styles.label} htmlFor="pw-current">
                  현재 비밀번호
                </label>
                <input
                  id="pw-current"
                  className={styles.input}
                  type="password"
                  autoComplete="current-password"
                  value={current}
                  onChange={(e) => setCurrent(e.target.value)}
                  required
                />
              </div>
              <div className={styles.field}>
                <label className={styles.label} htmlFor="pw-next">
                  새 비밀번호
                </label>
                <input
                  id="pw-next"
                  className={styles.input}
                  type="password"
                  autoComplete="new-password"
                  value={next}
                  onChange={(e) => setNext(e.target.value)}
                  required
                />
                <p className={styles.hint}>8자 이상 — 형태 규칙은 없습니다.</p>
              </div>
              <div className={styles.field}>
                <label className={styles.label} htmlFor="pw-confirm">
                  새 비밀번호 확인
                </label>
                <input
                  id="pw-confirm"
                  className={styles.input}
                  type="password"
                  autoComplete="new-password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                />
              </div>
              {error && <p className={styles.error}>{error}</p>}
              <button type="submit" className={styles.submit} disabled={busy}>
                {busy ? "변경 중…" : "변경"}
              </button>
            </>
          )}
        </form>
      </div>
    </div>
  );
}

export function UserMenu() {
  const { user, onLogout } = useAuth();
  const [pwOpen, setPwOpen] = useState(false);
  if (!user) return null;
  return (
    <span className={styles.user}>
      <span className={styles.userName}>{user.username}</span>
      <span className={styles.userRole}>{user.role === "owner" ? "소유자" : "멤버"}</span>
      <button
        type="button"
        className={styles.logout}
        onClick={() => setPwOpen(true)}
        title="내 비밀번호 변경"
      >
        비밀번호 변경
      </button>
      <button type="button" className={styles.logout} onClick={onLogout} title="로그아웃">
        로그아웃
      </button>
      {pwOpen && <PasswordModal onClose={() => setPwOpen(false)} />}
    </span>
  );
}
