/** 로그인 · 최초 소유자 부트스트랩 화면 (이슈 13 E항).
 *
 *  ## 캔버스를 잃지 않는 방법
 *
 *  세션이 도중에 끊겼을 때(만료·로그아웃·서버 재기동) 앱을 언마운트하고 로그인
 *  화면으로 "전환"하면 편집 중이던 캔버스가 메모리에서 사라진다. 그래서 여기선
 *  **children을 마운트한 채로 오버레이만 덮는다** — 재로그인하면 오버레이가
 *  사라지고 작업이 그 자리에 그대로 있다. localStorage draft도 건드리지 않는다.
 *
 *  첫 진입에서 인증이 없을 때만(아직 아무것도 그리지 않은 상태) 화면 전체를
 *  차지한다 — 그때는 잃을 것이 없다.
 */

import { Fragment, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import styles from "./AuthGate.module.css";
import { LoadFailure } from "./LoadFailure";
import {
  bootstrapOwner,
  getAuthState,
  login as loginRequest,
  logout as logoutRequest,
  UNAUTHORIZED_EVENT,
  type AuthState,
  type AuthUser,
} from "./auth";
import { AuthContext } from "./auth-context";
import { clearScopedStorage, setScopedUser } from "./user-scope";

type Phase = "loading" | "locked" | "bootstrap" | "login" | "ready";

function phaseOf(state: AuthState): Phase {
  if (state.locked_reason) return "locked";
  if (state.authenticated) return "ready";
  return state.bootstrap_required ? "bootstrap" : "login";
}

interface FormProps {
  mode: "login" | "bootstrap";
  onSubmit: (username: string, password: string) => Promise<void>;
}

function CredentialsForm({ mode, onSubmit }: FormProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isBootstrap = mode === "bootstrap";

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (isBootstrap && password !== confirm) {
      setError("비밀번호 확인이 일치하지 않습니다.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(username, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "요청에 실패했습니다.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className={styles.form} onSubmit={handleSubmit}>
      <h1 className={styles.title}>{isBootstrap ? "소유자 계정 만들기" : "로그인"}</h1>
      <p className={styles.lead}>
        {isBootstrap
          ? "이 앱을 처음 실행했습니다. 관리 권한을 가질 소유자 계정을 만드세요. 이 화면은 한 번만 나타납니다."
          : "swing-trader 계정으로 로그인하세요."}
      </p>

      <label className={styles.field}>
        <span className={styles.label}>사용자명</span>
        <input
          className={styles.input}
          name="username"
          autoComplete="username"
          autoFocus
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
      </label>

      <label className={styles.field}>
        <span className={styles.label}>비밀번호</span>
        <input
          className={styles.input}
          name="password"
          type="password"
          autoComplete={isBootstrap ? "new-password" : "current-password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>

      {isBootstrap && (
        <label className={styles.field}>
          <span className={styles.label}>비밀번호 확인</span>
          <input
            className={styles.input}
            name="confirm"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </label>
      )}

      {isBootstrap && (
        <p className={styles.hint}>
          사용자명은 영문/숫자로 시작하는 3~32자, 비밀번호는 8자 이상입니다.
        </p>
      )}

      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}

      <button className={styles.submit} type="submit" disabled={busy}>
        {busy ? "처리 중…" : isBootstrap ? "소유자 계정 만들기" : "로그인"}
      </button>
    </form>
  );
}

export function AuthGate({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [lockedReason, setLockedReason] = useState<string | null>(null);
  /** 앱을 그려도 되는가. 401 세션 만료로는 내려가지 않고(오버레이만 덮는다),
   *  **명시 로그아웃일 때만** false로 되돌려 화면을 비운다. */
  const [mountedApp, setMountedApp] = useState(false);
  /** 세션이 도중에 끊김 → children 위에 오버레이 */
  const [sessionLost, setSessionLost] = useState(false);
  /** 지금 마운트된 앱이 **누구의 것인가** (이슈 14 E항).
   *
   *  세션 만료(401)로는 비우지 않는다 — 비우면 리마운트가 일어나 이슈 13이
   *  지키기로 한 "편집 중이던 캔버스"가 날아간다. 같은 사람이 다시 로그인하면
   *  key가 그대로라 화면이 보존되고, **다른 사람**이 로그인하면 key가 바뀌어
   *  App이 통째로 리마운트된다 = 이전 사용자의 메모리 상태가 남지 않는다. */
  const [appUserId, setAppUserId] = useState<string | null>(null);
  /** 서버에게 상태를 **물어보지 못했다** (감사 F-13).
   *
   *  백엔드가 죽은 채로 처음 들어오면 예전에는 그냥 평범한 로그인 화면이었다.
   *  로그인을 눌러야 `HTTP 502`가 뜨고, 그것도 "서버가 없다"는 말은 아니었다.
   *  최초 실행(소유자 만들기)인지 아닌지조차 **모르는 상태**이므로 그렇게
   *  적는다 — 다른 화면들이 쓰는 것과 같은 문장으로. */
  const [stateError, setStateError] = useState<string | null>(null);
  /** [다시 시도] 카운터 — 값이 바뀌면 아래 효과가 다시 돈다. */
  const [retry, setRetry] = useState(0);

  // 첫 진입 1회: 서버에 현재 상태를 묻는다. setState는 전부 응답 콜백 안에서만
  // 일어난다 — 이펙트 본문에서 동기 setState를 하지 않기 위한 형태.
  useEffect(() => {
    let alive = true;
    getAuthState()
      .then((state) => {
        if (!alive) return;
        setStateError(null);
        setLockedReason(state.locked_reason);
        setUser(state.user);
        setPhase(phaseOf(state));
        if (state.authenticated && state.user) {
          // 저장소 스코프를 **앱을 그리기 전에** 심는다 — App이 마운트하며
          // 초안·결과 캐시를 읽는데, 그때 이미 내 키를 봐야 한다.
          setScopedUser(state.user.id);
          setAppUserId(state.user.id);
          setMountedApp(true);
          setSessionLost(false);
        }
      })
      .catch((e: unknown) => {
        // 백엔드가 아직 안 떴을 수 있다 — 로그인 화면을 보여 주되, **그것이
        // 서버 상태를 몰라서 그린 화면이라는 것**을 함께 말한다 (F-13).
        if (!alive) return;
        setStateError(e instanceof Error ? e.message : "서버에 연결하지 못했습니다.");
        setPhase("login");
      });
    return () => {
      alive = false;
    };
  }, [retry]);

  useEffect(() => {
    const onUnauthorized = () => {
      setSessionLost(true);
      setUser(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const handleAuthenticated = useCallback((next: AuthUser) => {
    setScopedUser(next.id);
    setUser(next);
    setAppUserId(next.id);
    setPhase("ready");
    setMountedApp(true);
    setSessionLost(false);
  }, []);

  const handleLogout = useCallback(async () => {
    await logoutRequest();
    // 떠나는 사용자의 브라우저 흔적(초안 캔버스·결과 캐시·거래 모니터 슬롯)을
    // 지운다. 서버 쪽은 이미 사용자별로 갈려 있으니 여기서 남는 건 이 셋뿐이다.
    if (appUserId !== null) clearScopedStorage(appUserId);
    setScopedUser(null);
    setAppUserId(null);
    setUser(null);
    setSessionLost(false);
    setPhase("login");
    // **명시 로그아웃은 세션 만료와 다르다.** "캔버스를 잃지 않게"는 401로 세션이
    // 끊긴 경우의 요구였다. 로그아웃은 사용자가 자리를 비우겠다는 뜻이므로 앱을
    // 언마운트해 화면에서 지운다 — 오버레이(--scrim)는 반투명이라 그대로 두면
    // 다음 사람에게 이전 사용자의 캔버스가 비친다.
    setMountedApp(false);
  }, [appUserId]);

  const contextValue = useMemo(
    () => ({ user, onLogout: () => void handleLogout() }),
    [user, handleLogout],
  );

  if (phase === "loading") {
    return <div className={styles.screen}>확인 중…</div>;
  }

  if (phase === "locked") {
    return (
      <div className={styles.screen}>
        <div className={styles.card}>
          <h1 className={styles.title}>앱이 잠겼습니다</h1>
          <p className={styles.error} role="alert">
            {lockedReason}
          </p>
        </div>
      </div>
    );
  }

  const formMode = phase === "bootstrap" ? "bootstrap" : "login";
  const submit = async (username: string, password: string) => {
    const next =
      formMode === "bootstrap"
        ? await bootstrapOwner(username, password)
        : await loginRequest(username, password);
    handleAuthenticated(next);
  };

  // 아직 앱을 한 번도 그린 적이 없다 → 전체 화면 로그인(잃을 작업이 없다)
  if (!mountedApp) {
    return (
      <div className={styles.screen}>
        <div className={styles.card}>
          {/* "그냥 로그인 화면"과 "서버를 못 찾아 그린 로그인 화면"은 다르다 (F-13). */}
          {stateError && (
            <LoadFailure what="서버 상태" message={stateError}>
              <br />
              <span>
                백엔드가 응답하지 않아 로그인 화면을 그렸습니다 — 이 앱을 처음
                실행하는 것(소유자 계정 만들기)인지조차 알 수 없습니다. 서버를 띄운
                뒤 다시 시도하세요.
              </span>
              <br />
              <button
                type="button"
                className={styles.retry}
                onClick={() => setRetry((n) => n + 1)}
              >
                다시 시도
              </button>
            </LoadFailure>
          )}
          <CredentialsForm mode={formMode} onSubmit={submit} />
        </div>
      </div>
    );
  }

  return (
    <AuthContext.Provider value={contextValue}>
      {/* key = 현재 사용자 — 계정이 바뀌면 App이 통째로 리마운트돼 이전
          사용자의 메모리 상태(캔버스·결과·선택)가 남지 않는다 (이슈 14 E항).
          같은 사용자의 재로그인에서는 key가 그대로라 작업이 보존된다. */}
      <Fragment key={appUserId ?? "anonymous"}>{children}</Fragment>
      {sessionLost && (
        <div className={styles.overlay} role="dialog" aria-modal="true" aria-label="다시 로그인">
          <div className={styles.card}>
            <p className={styles.notice}>
              세션이 만료됐습니다. 다시 로그인하면 <strong>작업 중이던 캔버스가 그대로</strong>{" "}
              돌아옵니다.
            </p>
            <CredentialsForm mode={formMode} onSubmit={submit} />
          </div>
        </div>
      )}
    </AuthContext.Provider>
  );
}
