/** 사용자 관리 — 소유자 전용 (감사 D3).
 *
 *  `/auth/users`(목록·생성·비활성·삭제)는 이슈 13에서 구현됐는데 **부르는
 *  화면이 없었다**. README가 "소유자가 계정을 만들어 주면 여러 사람이 각자
 *  워크스페이스를 갖는다"고 안내하는데 실제로는 `curl` 없이는 멤버를 만들 수
 *  없었다. 빠진 건 관리 화면 하나였다.
 *
 *  **판정점**: 이 모달을 띄울지는 `isOwner(user)` 하나가 정한다(App이 mount를
 *  가른다). 인가의 진짜 판정은 서버(`accounts.py`의 owner_router)가 하고, 이
 *  화면은 그 결과를 사람이 읽을 말로 옮긴다 — 특히 "소유자 계정은 삭제·비활성화
 *  할 수 없습니다"(마지막 소유자 보호)는 백엔드가 이미 강제한다.
 *
 *  **비밀번호**: 입력은 `type="password"`로만 받고, 만든 뒤에는 어떤 상태에도
 *  남기지 않는다. 응답(`PublicUser`)에는 비밀번호가 없다 — 그 계약을 여기서
 *  깨지 않는다.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import styles from "./UsersModal.module.css";
import {
  createMember,
  deleteUser,
  listUsers,
  setUserDisabled,
  type AuthUser,
} from "./auth";
import { useAuth } from "./auth-context";

/** 포커스 가능한 요소 — 포커스 트랩 순환 대상 (ShortcutsModal과 동일 규약). */
const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface UsersModalProps {
  open: boolean;
  onClose: () => void;
}

export function UsersModal({ open, onClose }: UsersModalProps) {
  const { user: me } = useAuth();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [users, setUsers] = useState<AuthUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [newName, setNewName] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const applyUsers = useCallback((list: AuthUser[]) => {
    setUsers(list);
    setError(null);
  }, []);

  const refresh = useCallback(
    () => listUsers().then(applyUsers, (e: Error) => setError(e.message)),
    [applyUsers],
  );

  // 열릴 때 1회 로드. 효과 본문에서 직접 setState하지 않는다(콜백 안에서만) —
  // 열려 있는 사이 닫히면 cancelled로 늦은 응답을 버린다.
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    listUsers().then(
      (list) => {
        if (!cancelled) applyUsers(list);
      },
      (e: Error) => {
        if (!cancelled) setError(e.message);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [open, applyUsers]);

  // Esc 닫기 + 포커스 트랩 — ShortcutsModal의 참고 구현을 그대로 따른다.
  const focusables = useCallback(
    () => Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []),
    [],
  );

  useEffect(() => {
    if (!open) return;
    const restoreTo = document.activeElement as HTMLElement | null;
    focusables()[0]?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
        return;
      }
      if (e.key !== "Tab") return;
      const list = focusables();
      if (list.length === 0) {
        e.preventDefault();
        return;
      }
      const first = list[0];
      const last = list[list.length - 1];
      const active = document.activeElement;
      const inside = dialogRef.current?.contains(active) ?? false;
      if (e.shiftKey && (!inside || active === first)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (!inside || active === last)) {
        e.preventDefault();
        first.focus();
      }
    };

    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      restoreTo?.focus?.();
    };
  }, [open, onClose, focusables]);

  /** 한 번에 하나씩 — 실패하면 서버가 준 문장을 그대로 보여 준다. */
  const run = useCallback(
    async (action: () => Promise<unknown>, success?: string) => {
      setBusy(true);
      setNotice(null);
      try {
        await action();
        setError(null);
        if (success) setNotice(success);
        await refresh();
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [refresh],
  );

  const handleCreate = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const username = newName.trim();
      const password = newPassword;
      if (!username || !password) {
        setError("사용자명과 비밀번호를 모두 입력해 주세요.");
        return;
      }
      void run(async () => {
        await createMember(username, password);
        setNewName("");
        setNewPassword(""); // 성공/실패와 무관하게 비밀번호는 화면에 남기지 않는다
      }, `멤버 '${username}'을(를) 만들었습니다. 이 사용자명과 비밀번호를 본인에게 직접 전달하세요.`);
    },
    [newName, newPassword, run],
  );

  const handleDelete = useCallback(
    (target: AuthUser) => {
      const ok = window.confirm(
        `'${target.username}' 계정을 삭제합니다. 되돌릴 수 없습니다.\n\n` +
          `· 이 사람은 더 이상 로그인할 수 없습니다\n` +
          `· 이 사람이 저장한 워크스페이스·실행 이력은 디스크에 그대로 남습니다\n\n` +
          `계속할까요?`,
      );
      if (!ok) return;
      void run(() => deleteUser(target.id), `'${target.username}' 계정을 삭제했습니다.`);
    },
    [run],
  );

  if (!open) return null;

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label="사용자 관리"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <span className={styles.title}>사용자 관리</span>
          <button
            type="button"
            className={styles.close}
            onClick={onClose}
            aria-label="닫기"
            title="닫기 (Esc)"
          >
            ✕
          </button>
        </header>

        <div className={styles.body}>
          <p className={styles.lead}>
            멤버는 <strong>자기 워크스페이스만</strong> 보고, 거래 평면(자동매매·실주문·실행
            정책)은 소유자 전용입니다. 계정은 소유자만 만들 수 있습니다.
          </p>

          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p className={styles.notice} role="status">
              {notice}
            </p>
          )}

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>계정 ({users?.length ?? "…"})</h4>
            {users === null ? (
              <p className={styles.empty}>불러오는 중…</p>
            ) : users.length === 0 ? (
              <p className={styles.empty}>계정이 없습니다.</p>
            ) : (
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th className={styles.th}>사용자명</th>
                    <th className={styles.th}>역할</th>
                    <th className={styles.th}>상태</th>
                    <th className={styles.thRight}>조작</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className={styles.td}>
                        {u.username}
                        {u.id === me?.id && <span className={styles.meTag}>나</span>}
                      </td>
                      <td className={styles.td}>
                        {u.role === "owner" ? "소유자" : "멤버"}
                      </td>
                      <td className={styles.td}>
                        <span className={u.disabled ? styles.stateOff : styles.stateOn}>
                          {u.disabled ? "비활성" : "활성"}
                        </span>
                      </td>
                      <td className={styles.tdRight}>
                        {u.role === "owner" ? (
                          // 잿빛 버튼을 남기지 않는다 — 소유자 계정의 비활성·삭제는
                          // 권한을 얻으면 열리는 종류가 아니라 백엔드가 영구히 막는다.
                          <span className={styles.ownerNote}>
                            소유자 계정 — 비활성화·삭제 불가
                          </span>
                        ) : (
                          <>
                            <button
                              type="button"
                              className={styles.rowButton}
                              disabled={busy}
                              onClick={() =>
                                void run(
                                  () => setUserDisabled(u.id, !u.disabled),
                                  u.disabled
                                    ? `'${u.username}'을(를) 활성화했습니다.`
                                    : `'${u.username}'을(를) 비활성화했습니다. 이제 로그인할 수 없습니다.`,
                                )
                              }
                              title={
                                u.disabled
                                  ? "다시 로그인할 수 있게 합니다"
                                  : "계정을 남긴 채 로그인만 막습니다"
                              }
                            >
                              {u.disabled ? "활성화" : "비활성화"}
                            </button>
                            <button
                              type="button"
                              className={`${styles.rowButton} ${styles.dangerButton}`}
                              disabled={busy}
                              onClick={() => handleDelete(u)}
                              title="계정을 삭제합니다 (되돌리기 없음)"
                            >
                              삭제
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>멤버 추가</h4>
            <form className={styles.form} onSubmit={handleCreate}>
              <label className={styles.field}>
                <span className={styles.fieldLabel}>사용자명</span>
                <input
                  className={styles.input}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  autoComplete="off"
                  disabled={busy}
                  aria-label="새 멤버 사용자명"
                />
              </label>
              <label className={styles.field}>
                <span className={styles.fieldLabel}>비밀번호</span>
                <input
                  className={styles.input}
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  autoComplete="new-password"
                  disabled={busy}
                  aria-label="새 멤버 비밀번호"
                />
              </label>
              <button type="submit" className={styles.submit} disabled={busy}>
                추가
              </button>
            </form>
            <p className={styles.hint}>
              사용자명은 영문/숫자로 시작하는 3~32자, 비밀번호는 8자 이상입니다. 만든
              비밀번호는 다시 볼 수 없으니 본인에게 직접 전달하세요.
            </p>
          </section>
        </div>
      </div>
    </div>
  );
}
