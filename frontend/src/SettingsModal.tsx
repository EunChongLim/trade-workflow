import { useEffect, useState } from "react";

import { ApiCallError, getSettings, putSettings } from "./api";
import { chatModelOptions } from "./chat-models";
import {
  deleteClaudeToken,
  getClaudeAuthStatus,
  openClaudeLogin,
  saveClaudeToken,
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
}

export function SettingsModal({ open, onClose }: SettingsModalProps) {
  // 테마는 서버 설정이 아니라 브라우저 로컬 상태 — [저장]과 무관하게 즉시 적용된다.
  const themePref = useThemePref();
  const [value, setValue] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [turnTimeout, setTurnTimeout] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Claude 연결 (이슈 04) — 상태는 버튼 클릭 시만 확인 (사용자 확정)
  const [authStatus, setAuthStatus] = useState<ClaudeAuthStatus | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authMsg, setAuthMsg] = useState<string | null>(null);
  const [tokenInput, setTokenInput] = useState("");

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
      setChatModel("");
      setTurnTimeout("");
      setAuthStatus(null);
      setAuthMsg(null);
      setTokenInput("");
    };
  }, [open]);

  // ── Claude 연결 핸들러 (이슈 04) ──────────────────────────────────────────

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
      setAuthMsg(s.connected ? "토큰 저장 + 연결 확인 완료 ✓" : `토큰 저장됨 — 연결 실패: ${s.detail}`);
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
        max_inflight: Number(value),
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
              disabled={loading || saving}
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

          <h4 className={styles.sectionTitle}>Claude 연결</h4>
          <p className={styles.hint}>
            AI 조수는 Claude Code 구독 인증(키 비용 0원)을 사용합니다. 401 에러가
            나면 여기서 재연결하세요.
          </p>
          <div className={styles.authRow}>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onAuthCheck()}
              disabled={authBusy}
            >
              {authBusy ? "확인 중…" : "연결 확인"}
            </button>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onOpenLogin("login")}
              disabled={authBusy}
              title="데스크톱에 로그인 콘솔 창을 엽니다"
            >
              로그인 창 열기
            </button>
            <button
              type="button"
              className={styles.authButton}
              onClick={() => void onOpenLogin("setup-token")}
              disabled={authBusy}
              title="장기 토큰(만료 재발 방지) 발급 창을 엽니다"
            >
              장기 토큰 발급 창
            </button>
          </div>
          {authStatus && (
            <p className={authStatus.connected ? styles.authOk : styles.authBad}>
              {authStatus.connected ? "✅ 연결됨" : `❌ ${authStatus.detail}`}
              {authStatus.token_saved && " · 장기 토큰 저장됨 ✓"}
            </p>
          )}
          <div className={styles.field}>
            <label className={styles.label} htmlFor="claude-token">
              장기 토큰 (sk-ant-oat…)
            </label>
            <input
              id="claude-token"
              className={styles.input}
              type="password"
              placeholder="발급 창에서 복사한 토큰 붙여넣기"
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
