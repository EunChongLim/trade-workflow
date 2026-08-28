import { useEffect, useRef, useState } from "react";

import {
  ApiCallError,
  deleteEnvKey,
  getSettings,
  listEnvKeys,
  putEnvKey,
  putSettings,
  testAutotradeNotify,
  type AutotradeNotifyState,
  type EnvKeyEntry,
  type NotifyTestResult,
} from "./api";
import { isOwner, useAuth } from "./auth-context";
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
import { LoadFailure } from "./LoadFailure";
import { useModalChrome } from "./modal-chrome";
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
  // 소유자 전용 UI의 **단일 판정점**(auth-context). 서버는 별개로 403/None을 낸다.
  const { user } = useAuth();
  const owner = isOwner(user);
  const [value, setValue] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [turnTimeout, setTurnTimeout] = useState("");
  const [loaded, setLoaded] = useState(false);
  /** 동시 요청 한도는 **공유 자원 정책**이라 소유자만 바꾼다 (이슈 14 C항). */
  const [inflightEditable, setInflightEditable] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** **설정 조회**의 실패 — 저장 실패(`error`)와 다른 자리에 둔다 (감사 F-5).
   *
   *  백엔드가 죽으면 `getSettings()`가 깨지고, 그 뒤로 `notify`가 `null`이라
   *  소유자 전용 `자동매매 알림` 섹션이 통째로 사라졌다. 소유자가 보는 화면이
   *  **멤버 화면과 똑같아지고** 안내는 하단의 `HTTP 502` 한 줄뿐이었다 —
   *  "못 물어봤다"가 "그런 기능이 없다"로 읽히던 자리다. */
  const [loadError, setLoadError] = useState<string | null>(null);
  // 자동매매 알림 (이슈 D). `notify`는 서버가 말해 주는 **현재 실상**(어디로
  // 가는가·토큰이 있는가)이고, `chatId`는 편집 중인 입력값이다. 둘을 섞으면
  // "저장 안 한 값"이 "지금 알림이 켜졌다"로 보인다.
  const [notify, setNotify] = useState<AutotradeNotifyState | null>(null);
  const [chatId, setChatId] = useState("");
  const [notifyTest, setNotifyTest] = useState<NotifyTestResult | null>(null);
  const [notifyTesting, setNotifyTesting] = useState(false);
  // Claude 연결 (이슈 04 → 12).
  // 이슈 04 당시 "상태는 버튼 클릭 시만"이었던 이유는 확인이 `claude -p` 실호출
  // (60초·토큰)이었기 때문이다. 이슈 12에서 조회가 `auth status --json`으로
  // 바뀌어 즉시·무료가 됐으므로, 열자마자 1회 조회해 계정을 보여준다.
  // 비싼 실호출은 [호출 테스트]로 분리돼 여전히 명시 클릭에만 돈다.
  const [authStatus, setAuthStatus] = useState<ClaudeAuthStatus | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authMsg, setAuthMsg] = useState<string | null>(null);
  const [tokenInput, setTokenInput] = useState("");
  /** Claude 상태 **조회 자체**의 실패 — 예전에는 조용히 삼켜서 상태줄이 아예
   *  사라졌다. 사라진 줄은 "연결 안 됨"도 "연결 됨"도 아닌 침묵이었다 (F-5). */
  const [authLoadError, setAuthLoadError] = useState<string | null>(null);
  const authSectionRef = useRef<HTMLHeadingElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  // Esc 닫기 + 포커스 트랩 + 포커스 복원 — 공용 한 벌 (F-3: Tab 5회에
  // 라이브러리 패널까지 빠져나가던 자리).
  useModalChrome({ open, onClose, dialogRef });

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
          setNotify(s.autotrade_notify ?? null);
          setChatId(s.autotrade_notify?.chat_id ?? "");
          setLoaded(true);
        }
      })
      .catch((e) => {
        if (!cancelled) setLoadError((e as Error).message);
      });
    // cleanup: 다음 open을 위해 초기화 (effect 본문 동기 setState 회피).
    return () => {
      cancelled = true;
      setLoaded(false);
      setError(null);
      setLoadError(null);
      setAuthLoadError(null);
      setValue("");
      setInflightEditable(true);
      setChatModel("");
      setTurnTimeout("");
      setNotify(null);
      setChatId("");
      setNotifyTest(null);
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
      .catch((e) => {
        // 조용히 삼키면 상태줄이 통째로 사라져 "연결 정보가 없는 화면"이 된다.
        // 못 물어봤다는 사실을 그대로 말하고 [연결 확인] 재시도로 넘긴다 (F-5).
        if (!cancelled) setAuthLoadError((e as Error).message);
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
      setAuthLoadError(null);
    } catch (e) {
      // 재시도도 못 물어봤으면 "모른다"를 계속 띄운 채로 둔다 (F-5).
      setAuthLoadError((e as Error).message);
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

  const loading = !loaded && !loadError;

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
        // 멤버는 아예 보내지 않는다(403이 개인 설정 저장까지 통째로 깬다).
        // 빈 문자열은 "알림 끄기"라 정상 값이므로 `undefined`로 접지 않는다.
        autotrade_notify_chat_id: owner ? chatId.trim() : undefined,
      });
      setValue(String(saved.max_inflight));
      setChatModel(saved.chat_model ?? "");
      setTurnTimeout(String(saved.chat_turn_timeout_sec ?? 600));
      setNotify(saved.autotrade_notify ?? null);
      setChatId(saved.autotrade_notify?.chat_id ?? "");
      onClose();
    } catch (e) {
      if (e instanceof ApiCallError && e.status === 422) {
        setError(
          "입력 값을 확인해 주세요 — 동시 요청은 1 이상 정수, 타임아웃은 30~3600초, " +
            "알림 chat_id는 숫자(예: 123456789, 그룹은 -1001234567890) 또는 @공개채널이름입니다.",
        );
      } else {
        setError((e as Error).message);
      }
    } finally {
      setSaving(false);
    }
  };

  /** [테스트 전송] — 실제로 텔레그램에 한 줄 보낸다. **자동 호출 지점 없음.** */
  const onNotifyTest = async () => {
    setNotifyTesting(true);
    setNotifyTest(null);
    try {
      setNotifyTest(await testAutotradeNotify());
    } catch (e) {
      setNotifyTest({
        ok: false,
        reason: "request_failed",
        detail: `서버에 요청하지 못했습니다 — ${(e as Error).message}`,
        chat_id: "",
      });
    } finally {
      setNotifyTesting(false);
    }
  };

  // 저장되지 않은 편집이 남아 있으면 [테스트 전송]은 **저장된 값**으로 나간다.
  // 그걸 모르면 "고쳤는데 왜 옛날 채널로 가지?"가 된다 — 미리 말한다.
  const chatIdDirty = owner && notify !== null && chatId.trim() !== notify.chat_id;
  // 알림이 실제로 살아 있으려면 대상과 토큰이 **둘 다** 있어야 한다.
  const notifyOff = notify !== null && (!notify.effective_chat_id || !notify.bot_token_set);

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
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
          {/* 설정을 못 읽었다는 사실을 **맨 위에서** 말한다 — 아래 입력란들이
              비어 있는 것은 "설정이 없다"가 아니라 "못 물어봤다"이다 (F-5). */}
          {loadError && (
            <LoadFailure what="설정" message={loadError}>
              <br />
              <span>
                아래 값들은 서버에서 읽은 값이 <strong>아닙니다</strong>. 이 상태에서는
                저장할 수 없습니다 — 백엔드가 응답하면 설정을 다시 열어 주세요.
                (테마는 이 브라우저에만 저장돼 서버와 무관하게 동작합니다.)
              </span>
            </LoadFailure>
          )}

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

          {/* 자동매매 알림 (이슈 D) — 거래 평면이라 소유자에게만 그린다.
              chat_id는 **비밀이 아니라** 마스킹하지 않는다. 봇 토큰은 여전히
              backend/.env 전용이고 값이 이 화면에 오지 않는다(존재 여부만). */}
          {/* 소유자인데 값을 못 읽은 경우 — 섹션을 **지우지 않는다**. 지우면
              소유자 화면이 멤버 화면과 구분되지 않는다(멤버는 이 섹션이 원래
              없다). 자리와 제목은 남기고 "모른다"를 적는다 (F-5). */}
          {owner && !notify && loadError && (
            <>
              <h4 className={styles.sectionTitle}>자동매매 알림 (텔레그램)</h4>
              <LoadFailure what="자동매매 알림 설정" message={loadError}>
                <br />
                <span>
                  이 섹션이 <strong>없어진 것이 아니라</strong> 값을 못 읽었습니다 —
                  알림이 켜져 있는지 꺼져 있는지도 알 수 없습니다.
                </span>
              </LoadFailure>
            </>
          )}

          {owner && notify && (
            <>
              <h4 className={styles.sectionTitle}>자동매매 알림 (텔레그램)</h4>
              <p className={styles.hint}>
                무인 실행 결과·주문 거부·자동매매 중지를 받을 텔레그램 대상입니다.
                숫자 chat_id(예: <code>123456789</code>, 그룹·채널은{" "}
                <code>-1001234567890</code>) 또는 <code>@공개채널이름</code>을 넣고
                [저장]하세요. 비워 두면 알림이 꺼집니다.
              </p>

              {/* "지금 알림이 켜져 있는가" — 조용히 아무것도 안 가던 것이 이 이슈다. */}
              {notifyOff ? (
                <p className={styles.warning} role="status">
                  ⚠️ 알림이 꺼져 있습니다 —{" "}
                  {!notify.effective_chat_id && !notify.bot_token_set
                    ? "받을 대상(chat_id)도 봇 토큰도 없습니다."
                    : !notify.effective_chat_id
                      ? "받을 대상(chat_id)이 비어 있습니다."
                      : `봇 토큰이 없습니다 (backend/.env의 TELEGRAM_BOT_TOKEN — 설정 후 백엔드 재시작).`}{" "}
                  이 상태에서는 자동매매가 실행되거나 실패해도 아무 메시지도 가지 않습니다.
                </p>
              ) : (
                <p className={styles.notifyOn} role="status">
                  ✅ 알림 켜짐 — <code>{notify.effective_chat_id}</code>
                  {notify.source === "env" && ` (환경변수 ${notify.env_var})`}로 갑니다.
                </p>
              )}

              <div className={styles.field}>
                <label className={styles.label} htmlFor="autotrade-notify-chat-id">
                  알림 chat_id
                </label>
                <input
                  id="autotrade-notify-chat-id"
                  className={`${styles.input} ${styles.inputWide}`}
                  type="text"
                  inputMode="text"
                  placeholder="비워 두면 알림 꺼짐"
                  value={chatId}
                  disabled={loading || saving}
                  onChange={(e) => setChatId(e.target.value)}
                />
              </div>

              {/* 설정과 env가 다를 때 "왜 저기로 가지?"를 화면만 보고 풀 수 있게 한다. */}
              {notify.env_chat_id && (
                <p className={styles.hint}>
                  환경변수 <code>{notify.env_var}</code>에 <code>{notify.env_chat_id}</code>이(가)
                  있습니다 — 화면 없이 켜 두기 위한 <strong>폴백</strong>이라, 위 입력란에
                  값이 있으면 <strong>항상 이 화면의 값이 이깁니다</strong>.
                </p>
              )}

              {chatIdDirty && (
                <p className={styles.hint}>
                  ✏️ 입력란을 고쳤지만 아직 저장하지 않았습니다 — [테스트 전송]은{" "}
                  <strong>저장된 값</strong>으로 나갑니다.
                </p>
              )}

              <div className={styles.authRow}>
                <button
                  type="button"
                  className={styles.authButton}
                  onClick={() => void onNotifyTest()}
                  disabled={notifyTesting || loading || saving}
                  title="저장된 대상으로 텔레그램 메시지를 실제로 1건 보냅니다"
                >
                  {notifyTesting ? "보내는 중…" : "테스트 전송"}
                </button>
              </div>
              <p className={styles.hint}>
                실제 메시지 1건이 나갑니다. 이 버튼을 누를 때만 전송되며, 설정을
                열거나 저장하는 것으로는 아무것도 보내지 않습니다.
              </p>
              {notifyTest && (
                <p
                  className={notifyTest.ok ? styles.authOk : styles.authBad}
                  role="status"
                >
                  {notifyTest.ok ? "✅ 전송 성공" : "❌ 전송 실패"}
                  {notifyTest.chat_id && ` (→ ${notifyTest.chat_id})`} — {notifyTest.detail}
                </p>
              )}
            </>
          )}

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

          <EnvKeysSection />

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
          {/* 상태줄이 통째로 사라지면 "연결 정보가 없는 화면"이 된다 — 못
              물어봤다는 사실을 그 자리에 남긴다 (F-5). */}
          {!authStatus && authLoadError && (
            <LoadFailure what="Claude 연결 상태" message={authLoadError}>
              <br />
              <span>
                연결이 끊겼다는 뜻이 아닙니다 — 상태를 물어보지 못했습니다. 아래
                [연결 확인]으로 다시 시도할 수 있습니다.
              </span>
            </LoadFailure>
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
            disabled={loading || saving || loadError !== null}
            title={
              loadError !== null
                ? "설정을 읽지 못해 저장할 수 없습니다 — 지금 저장하면 못 읽은 값을 빈 값으로 덮게 됩니다."
                : undefined
            }
          >
            {saving ? "저장 중…" : "저장"}
          </button>
        </footer>
      </div>
    </div>
  );
}


// ── 런타임 API 키 표 (owner 전용) — 동적 노드의 키 등록 (ADR 0015 동반 면) ──
// 노드가 빌드 잡으로 늘어나면 필요한 외부 API 키도 늘어난다(예: news_score의
// NAVER_*). .env 손편집·재시작 대신 여기서 관리하고 저장 즉시 반영된다.
// 서버는 마스킹 미리보기만 내려준다 — 수정 = 새 값 입력(덮어쓰기).
// 멤버는 403 — 섹션 자체를 그리지 않는다.

export function EnvKeysSection() {
  const [keys, setKeys] = useState<EnvKeyEntry[] | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [newName, setNewName] = useState("");
  const [newValue, setNewValue] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    listEnvKeys()
      .then(setKeys)
      .catch((e) => {
        if (e instanceof ApiCallError && e.status === 403) setForbidden(true);
        else setErr(e instanceof Error ? e.message : String(e));
      });
  }, []);

  if (forbidden) return null;

  const apply = (promise: Promise<EnvKeyEntry[]>): void => {
    setBusy(true);
    setErr(null);
    promise
      .then((next) => {
        setKeys(next);
        setEdits({});
        setNewName("");
        setNewValue("");
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false));
  };

  return (
    <>
      <h4 className={styles.sectionTitle}>API 키 (환경변수)</h4>
      <p className={styles.hint}>
        노드가 쓰는 외부 API 키를 등록합니다 — 저장 즉시 적용되며 재시작이
        필요 없습니다. <code>.env</code> 파일의 키도 함께 표시되며, 여기서
        저장한 값이 <code>.env</code>보다 우선합니다. 값은 보안상 끝 4자리만
        표시되고, 수정은 새 값을 입력해 덮어씁니다. NAVER 키는 신규 네이버 API
        Hub와 구 개발자센터 발급분 모두 지원합니다. (Claude는 구독 인증이라
        ANTHROPIC_API_KEY는 등록 불가)
      </p>
      {keys !== null && keys.length > 0 && (
        <table className={styles.envKeysTable}>
          <thead>
            <tr>
              <th>이름</th>
              <th>값</th>
              <th>새 값</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k.name}>
                <td>
                  <code>{k.name}</code>{" "}
                  {/* 출처 — .env의 기존 키가 안 보이면 "키가 없다"로 읽혀
                      유효한 키를 덮는 사고가 난다(2026-08-28 NAVER 401). */}
                  {k.source === "dotenv" && (
                    <span className={styles.envKeySourceBadge}>.env</span>
                  )}
                  {k.overrides_dotenv && (
                    <span
                      className={styles.envKeySourceBadge}
                      title="설정에서 저장한 값이 .env의 같은 키보다 우선 적용되고 있습니다 — 삭제하면 .env 값으로 복원됩니다"
                    >
                      .env 값을 덮는 중
                    </span>
                  )}
                </td>
                <td>{k.preview}</td>
                <td>
                  <input
                    aria-label={`${k.name} 새 값`}
                    className={styles.input}
                    type="password"
                    placeholder="변경 시 입력"
                    value={edits[k.name] ?? ""}
                    disabled={busy}
                    onChange={(e) =>
                      setEdits((prev) => ({ ...prev, [k.name]: e.target.value }))
                    }
                  />
                </td>
                <td>
                  <button
                    type="button"
                    className={styles.authButton}
                    disabled={busy || !(edits[k.name] ?? "").trim()}
                    onClick={() => apply(putEnvKey(k.name, edits[k.name] ?? ""))}
                  >
                    저장
                  </button>{" "}
                  {/* .env 파일 키는 스토어 항목이 아니라 삭제 대상이 아니다 —
                      .env는 파일에서 직접 관리한다. */}
                  {k.source === "store" && (
                    <button
                      type="button"
                      className={styles.authButton}
                      disabled={busy}
                      title={
                        k.overrides_dotenv
                          ? "삭제하면 .env 값으로 즉시 복원됩니다"
                          : undefined
                      }
                      onClick={() => apply(deleteEnvKey(k.name))}
                    >
                      삭제
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className={styles.field}>
        <input
          aria-label="새 키 이름"
          className={styles.input}
          placeholder="이름 (예: NAVER_CLIENT_ID)"
          value={newName}
          disabled={busy}
          onChange={(e) => setNewName(e.target.value.toUpperCase())}
        />
        <input
          aria-label="새 키 값"
          className={styles.input}
          type="password"
          placeholder="값"
          value={newValue}
          disabled={busy}
          onChange={(e) => setNewValue(e.target.value)}
        />
        <button
          type="button"
          className={styles.authButton}
          disabled={busy || !newName.trim() || !newValue.trim()}
          onClick={() => apply(putEnvKey(newName.trim(), newValue))}
        >
          추가
        </button>
      </div>
      {err && <p className={styles.error}>{err}</p>}
    </>
  );
}
