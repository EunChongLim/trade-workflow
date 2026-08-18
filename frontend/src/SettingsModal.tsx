import { useEffect, useRef, useState } from "react";

import { ApiCallError, getSettings, putSettings } from "./api";
import { chatModelOptions } from "./chat-models";
import { authTone } from "./claude-auth-tone";
import {
  SETUP_TOKEN_COMMAND,
  deleteClaudeToken,
  getClaudeAuthStatus,
  openClaudeLogin,
  saveClaudeToken,
  verifyClaudeConnection,
  type ClaudeAuthStatus,
} from "./chat";
import styles from "./SettingsModal.module.css";
import {
  THEME_PREFS,
  THEME_PREF_LABEL,
  setThemePref,
  useThemePref,
  type ThemePref,
} from "./theme";

export interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  /** 열자마자 Claude 연결 섹션으로 스크롤 — 채팅의 [연결 복구] 진입점 (이슈 12 C). */
  focusClaudeAuth?: boolean;
}

export function SettingsModal({
  open,
  onClose,
  focusClaudeAuth = false,
}: SettingsModalProps) {
  // 테마는 서버 설정이 아니라 브라우저 로컬 상태 — [저장]과 무관하게 즉시 적용된다.
  const themePref = useThemePref();
  const [value, setValue] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [turnTimeout, setTurnTimeout] = useState("");
  const [loaded, setLoaded] = useState(false);
  /** 동시 요청 한도는 **공유 자원 정책**이라 소유자만 바꾼다 (이슈 14 C항). */
  const [inflightEditable, setInflightEditable] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Claude 연결 (이슈 04 → 12).
  // 이슈 04 당시 "상태는 버튼 클릭 시만"이었던 이유는 확인이 `claude -p` 실호출
  // (60초·토큰)이었기 때문이다. 이슈 12에서 조회가 `auth status --json`으로
  // 바뀌어 즉시·무료가 됐으므로, 열자마자 1회 조회해 계정을 보여준다.
  // 비싼 실호출은 [호출 테스트]로 분리돼 여전히 명시 클릭에만 돈다.
  const [authStatus, setAuthStatus] = useState<ClaudeAuthStatus | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authMsg, setAuthMsg] = useState<string | null>(null);
  const [tokenInput, setTokenInput] = useState("");
  const authSectionRef = useRef<HTMLHeadingElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    getSettings()
      .then((s) => {
        if (!cancelled) {
          setValue(String(s.max_inflight));
          setInflightEditable(s.max_inflight_editable !== false);
          setChatModel(s.chat_model ?? "");
          setTurnTimeout(String(s.chat_turn_timeout_sec ?? 600));
          setLoaded(true);
        }
      })
      .catch((e) => {
        if (!cancelled) setError((e as Error).message);
      });
    // cleanup: 다음 open을 위해 초기화 (effect 본문 동기 setState 회피).
    return () => {
      cancelled = true;
      setLoaded(false);
      setError(null);
      setValue("");
      setInflightEditable(true);
      setChatModel("");
      setTurnTimeout("");
      setAuthStatus(null);
      setAuthMsg(null);
      setTokenInput("");
    };
  }, [open]);

  // ── Claude 연결 핸들러 (이슈 04 → 12) ─────────────────────────────────────

  // 열자마자 싼 조회 1회 — 계정 식별을 즉시 띄운다 (모델 호출 없음).
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    getClaudeAuthStatus()
      .then((s) => {
        if (!cancelled) setAuthStatus(s);
      })
      .catch(() => {
        // 조회 실패는 조용히 — 사용자가 [연결 확인]으로 재시도할 수 있다
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  // 채팅의 [연결 복구]로 들어온 경우 해당 섹션까지 스크롤
  useEffect(() => {
    if (!open || !focusClaudeAuth) return;
    authSectionRef.current?.scrollIntoView({ block: "start" });
  }, [open, focusClaudeAuth, authStatus]);

  const onAuthCheck = async () => {
    setAuthBusy(true);
    setAuthMsg(null);
    try {
      setAuthStatus(await getClaudeAuthStatus());
    } catch (e) {
      setAuthMsg((e as Error).message);
    } finally {
      setAuthBusy(false);
    }
  };

  /** 비싼 실호출 검증 — `auth status`가 loggedIn: true여도 토큰이 만료됐을 수 있다. */
  const onAuthVerify = async () => {
    setAuthBusy(true);
    setAuthMsg(null);
    try {
      setAuthStatus(await verifyClaudeConnection());
    } catch (e) {
      setAuthMsg((e as Error).message);
    } finally {
      setAuthBusy(false);
    }
  };

  const onCopyCommand = async () => {
    setAuthMsg(null);
    try {
      await navigator.clipboard.writeText(SETUP_TOKEN_COMMAND);
      setAuthMsg("명령어를 복사했어요 — 터미널에 붙여넣어 실행하세요");
    } catch {
      // 클립보드 권한이 없는 브라우저 — 화면의 명령어를 직접 선택 복사하면 된다
      setAuthMsg("복사에 실패했어요 — 위 명령어를 직접 선택해 복사하세요");
    }
  };

  const onOpenLogin = async (mode: "login" | "setup-token") => {
    setAuthMsg(null);
    try {
      await openClaudeLogin(mode);
      setAuthMsg(
        mode === "login"
          ? "로그인 창을 열었어요 — 창에서 /login 입력 → 브라우저 인증 → 여기서 [연결 확인]"
          : "발급 창을 열었어요 — 브라우저 인증 후 창에 표시된 sk-ant-oat… 토큰을 아래에 붙여넣고 저장하세요",
      );
    } catch (e) {
      setAuthMsg((e as Error).message);
    }
  };

  const onSaveToken = async () => {
    if (!tokenInput.trim()) return;
    setAuthBusy(true);
    setAuthMsg(null);
    try {
      const s = await saveClaudeToken(tokenInput.trim());
      setAuthStatus(s);
      setTokenInput("");
      // 저장 응답은 싼 조회라 "실제로 통하는지"까지는 모른다 — 다음 행동을 알려준다.
      setAuthMsg("토큰을 저장했어요 — [호출 테스트]로 실제 연결을 확인하세요");
    } catch (e) {
      setAuthMsg((e as Error).message);
    } finally {
      setAuthBusy(false);
    }
  };

  const onDeleteToken = async () => {
    setAuthBusy(true);
    setAuthMsg(null);
    try {
      await deleteClaudeToken();
      setAuthStatus(null);
      setAuthMsg("저장된 토큰을 삭제했어요 — 자격은 CLI 전역 로그인으로 돌아갑니다");
    } catch (e) {
      setAuthMsg((e as Error).message);
    } finally {
      setAuthBusy(false);
    }
  };

  if (!open) return null;

  const loading = !loaded && !error;

  const onSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const saved = await putSettings({
        // 멤버는 아예 보내지 않는다 — 보내면 서버가 403으로 막고 개인 설정
        // 저장까지 통째로 실패한다(바꾸지도 않은 값 때문에).
        max_inflight: inflightEditable ? Number(value) : undefined,
        chat_model: chatModel || undefined,
        chat_turn_timeout_sec: Number(turnTimeout),
      });
      setValue(String(saved.max_inflight));
      setChatModel(saved.chat_model ?? "");
      setTurnTimeout(String(saved.chat_turn_timeout_sec ?? 600));
      onClose();
    } catch (e) {
      if (e instanceof ApiCallError && e.status === 422) {
        setError("입력 값을 확인해 주세요 (정수만 — 동시 요청 ≥1, 타임아웃 30~3600초).");
      } else {
        setError((e as Error).message);
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label="설정"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <span className={styles.title}>설정</span>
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
          <h4 className={styles.sectionTitle}>화면 테마</h4>
          <p className={styles.hint}>
            장 마감 후에도 오래 보는 도구라 다크를 고를 수 있게 했습니다.
            &ldquo;시스템 설정 따름&rdquo;은 OS의 라이트/다크 설정을 그대로 따라갑니다.
            이 설정은 이 브라우저에만 저장되며 [저장]을 누르지 않아도 즉시 적용됩니다.
          </p>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="theme-pref">
              테마
            </label>
            <select
              id="theme-pref"
              className={styles.input}
              value={themePref}
              onChange={(e) => setThemePref(e.target.value as ThemePref)}
            >
              {THEME_PREFS.map((p) => (
                <option key={p} value={p}>
                  {THEME_PREF_LABEL[p]}
                </option>
              ))}
            </select>
          </div>

          <h4 className={styles.sectionTitle}>동시 요청 한도</h4>
          <p className={styles.hint}>
            전체시장 스캔 필터를 병렬 실행할 때 동시에 KIS로 보낼 수 있는
            요청 수의 상한입니다. 클수록 빠르지만 KIS 동시 세션 한도에
            걸릴 수 있습니다.
            {!inflightEditable && (
              <>
                {" "}
                이 값은 <strong>모든 사용자가 함께 쓰는 KIS 연결</strong>에 걸리는
                정책이라 소유자만 변경할 수 있습니다.
              </>
            )}
          </p>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="max-inflight">
              동시 in-flight 요청 (K)
            </label>
            <input
              id="max-inflight"
              className={styles.input}
              type="number"
              min={1}
              step={1}
              value={value}
              disabled={loading || saving || !inflightEditable}
              onChange={(e) => setValue(e.target.value)}
            />
          </div>
          <p className={styles.warning}>
            병렬을 많이 요청해도 KIS API가 동시 세션 한도로 막을 수
            있습니다. 이 값은 안전 상한일 뿐 별도 제약은 없습니다 —
            무리하게 올리면 일부 조회가 실패할 수 있습니다.
          </p>

          <h4 className={styles.sectionTitle}>AI 조수 모델</h4>
          <p className={styles.hint}>
            채팅 패널에서 사용할 Claude 모델입니다. 변경은 다음 턴부터 즉시 반영됩니다.
          </p>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="chat-model">
              AI 조수 모델
            </label>
            <select
              id="chat-model"
              className={styles.input}
              value={chatModel}
              disabled={loading || saving}
              onChange={(e) => setChatModel(e.target.value)}
            >
              {chatModelOptions(chatModel).map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="chat-turn-timeout">
              AI 턴 타임아웃 (초)
            </label>
            <input
              id="chat-turn-timeout"
              className={styles.input}
              type="number"
              min={30}
              max={3600}
              step={10}
              value={turnTimeout}
              disabled={loading || saving}
              onChange={(e) => setTurnTimeout(e.target.value)}
            />
          </div>
          <p className={styles.hint}>
            한 응답이 이 시간을 넘으면 끊습니다. 진행 중에는 ⏹ 중단 버튼으로 즉시 끊을 수 있습니다.
          </p>

          <h4 className={styles.sectionTitle} ref={authSectionRef}>
            Claude 연결
          </h4>
          <p className={styles.hint}>
            AI 조수는 Claude Code 구독 인증(키 비용 0원)을 사용합니다. 401 에러가
            나면 여기서 재연결하세요.
          </p>

          {/* 상태 — 열자마자 채워지는 싼 조회 결과 (계정 식별).
              성공/실패 표시는 **두 축**을 함께 본다 (기능검증 D5):
              `logged_in`(자격이 등록됐나)과 `verified`(실제로 호출되나).
              예전에는 logged_in만 보고 이모지·색을 정해서, 호출 테스트가 401로
              실패한 자리에 "✅ 자격 증명 만료·무효 … 호출 실패 ✗"처럼 초록
              체크가 붙었다 — 사용자가 "연결 정상"으로 오인하기 딱 좋았다. */}
          {authStatus && (
            <p className={styles[authTone(authStatus).className]} role="status">
              {authTone(authStatus).icon} {authTone(authStatus).headline}
              {" — "}
              {authStatus.detail}
              {authStatus.verified === true && " · 호출 확인 ✓"}
              {authStatus.verified === false && " · 호출 실패 ✗"}
              {authStatus.token_saved && " · 장기 토큰 저장됨 ✓"}
            </p>
          )}
          {authStatus?.account && (
            <p className={styles.authAccount}>
              👤 {authStatus.account.email ?? "(이메일 없음)"}
              {authStatus.account.subscription_type &&
                ` · ${authStatus.account.subscription_type}`}
              {authStatus.account.auth_method &&
                ` · ${authStatus.account.auth_method}`}
            </p>
          )}

          <div className={styles.authRow}>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onAuthCheck()}
              disabled={authBusy}
              title="계정·로그인 여부만 다시 읽습니다 (즉시, 토큰 소모 없음)"
            >
              {authBusy ? "확인 중…" : "연결 확인"}
            </button>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onAuthVerify()}
              disabled={authBusy}
              title="Claude를 실제로 1회 호출해 봅니다 — 로그인돼 보여도 토큰이 만료됐을 수 있어 확실한 검사지만 수십 초 걸립니다"
            >
              호출 테스트
            </button>
          </div>

          {/* 재연결 절차 — 콘솔 창 없이 브라우저 안에서 끝난다 (이슈 12 B).
              `claude setup-token`은 raw-mode TTY를 요구해 서버가 대신 띄우고
              URL을 흘려보낼 수 없다(backend chat/auth.py 독스트링에 실측 기록).
              그래서 명령어를 복사해 사용자 터미널에서 실행하는 방식으로 마감했다. */}
          <ol className={styles.authSteps}>
            <li>
              아래 명령어를 복사해 터미널에서 실행합니다.
              <div className={styles.commandRow}>
                <code className={styles.command}>{SETUP_TOKEN_COMMAND}</code>
                <button
                  type="button"
                  className={styles.authButton}
                  onClick={() => void onCopyCommand()}
                  aria-label="명령어 복사"
                >
                  복사
                </button>
                {authStatus?.console_supported && (
                  <button
                    type="button"
                    className={styles.authButton}
                    onClick={() => void onOpenLogin("setup-token")}
                    disabled={authBusy}
                    aria-label="콘솔 창에서 실행"
                    title="같은 PC라면 콘솔 창을 대신 띄워 드립니다 (편의 기능)"
                  >
                    콘솔 창에서 실행
                  </button>
                )}
              </div>
            </li>
            <li>열린 브라우저에서 인증하고, 표시된 sk-ant-oat… 토큰을 복사합니다.</li>
            <li>아래 입력란에 붙여넣고 [토큰 저장]을 누릅니다 — 저장 즉시 반영됩니다.</li>
          </ol>

          <div className={styles.field}>
            <label className={styles.label} htmlFor="claude-token">
              장기 토큰 (sk-ant-oat…)
            </label>
            <input
              id="claude-token"
              className={styles.input}
              type="password"
              placeholder="발급된 토큰 붙여넣기"
              value={tokenInput}
              disabled={authBusy}
              onChange={(e) => setTokenInput(e.target.value)}
            />
          </div>
          <div className={styles.authRow}>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onSaveToken()}
              disabled={authBusy || !tokenInput.trim()}
            >
              토큰 저장
            </button>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onDeleteToken()}
              disabled={authBusy}
              title="잘못된 토큰을 저장했다면 삭제로 원복하세요 (CLI 전역 로그인 사용)"
            >
              토큰 삭제
            </button>
            {authStatus?.console_supported && (
              <button
                type="button"
                className={styles.authButton}
                onClick={() => void onOpenLogin("login")}
                disabled={authBusy}
                title="장기 토큰 대신 CLI 전역 로그인을 다시 하려면 (편의 기능)"
              >
                로그인 콘솔 창
              </button>
            )}
          </div>
          {authMsg && <p className={styles.hint}>{authMsg}</p>}

          {error && <p className={styles.error}>{error}</p>}
        </div>

        <footer className={styles.footer}>
          <button
            type="button"
            className={styles.saveButton}
            onClick={onSave}
            disabled={loading || saving}
          >
            {saving ? "저장 중…" : "저장"}
          </button>
        </footer>
      </div>
    </div>
  );
}
