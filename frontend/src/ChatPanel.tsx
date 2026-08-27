/** AI 패널 — 캔버스 옆 도킹 채팅 (ADR 0010). 메시지 스트림·행동 카드·빠른 질문. */

import { useCallback, useEffect, useRef, useState } from "react";

import styles from "./ChatPanel.module.css";
import {
  approveNodeBuild,
  connectChat,
  createConversation,
  deleteConversation,
  eventTargetsThread,
  getActiveNodeBuild,
  getChatHistory,
  getClaudeAuthStatus,
  isAuthError,
  listConversations,
  openWorkspaceFromCard,
  rejectNodeBuild,
  restartBackend,
  restoreSnapshot,
  selectConversation,
  type ChatAction,
  type ChatSocket,
  type ClaudeAuthStatus,
  type ConversationMeta,
  type NodeBuildSnapshot,
} from "./chat";

interface ChatMessage {
  role: "user" | "assistant" | "system";
  text: string;
  actions: ChatAction[];
  /** 인증 실패 — 원문 대신 구조화된 복구 카드로 그린다 (이슈 12 C). */
  authFailure?: boolean;
}

interface Props {
  /** "ns/name" — user 턴 컨텍스트 */
  currentWorkspace?: string;
  /** 행동 카드 [열기] */
  onOpenWorkspace: (namespace: string, name: string) => void;
  /** AI 쓰기 → App 배지·새로고침 */
  onWorkspaceWritten: (namespace: string, name: string) => void;
  /** AI가 **이 스레드**에서 백테스트를 **시작**했다(끝을 기다리지 않는다 —
   *  Task C1) → 연구실의 "이번 대화 실행 횟수"가 따라간다. 완료·결과 선택은
   *  더 이상 이 콜백의 몫이 아니다 — 시작 시점엔 run_id도 in_sample_repeat도
   *  아직 존재하지 않는다(그건 완료 후 GET /runs/active의 result에만 있다).
   *  완료는 LabView의 ActiveRunPanel 폴링이 직접 담당한다. 다른 스레드
   *  이벤트에 흔들리지 않도록 `mine`일 때만 부른다. */
  onBacktestStarted?: (info: { workspace: string | null }) => void;
  /** [연결 복구] → 설정 모달의 Claude 연결 섹션으로 이동 (이슈 12 C) */
  onOpenSettings: () => void;
  /** 값이 바뀌면 Claude 연결 상태를 다시 읽는다 — 설정 모달에서 재연결·검증을
   *  마치고 돌아온 순간이 그 자리다(그때만 차단이 풀릴 수 있다). 싼 조회. */
  authRefreshKey?: number;
}

const QUICK_QUESTIONS = [
  "방금 백테스트 결과 해석해줘",
  "이 워크플로우의 개선점을 알려줘",
];

export function ChatPanel({
  currentWorkspace,
  onOpenWorkspace,
  onWorkspaceWritten,
  onBacktestStarted,
  onOpenSettings,
  authRefreshKey = 0,
}: Props) {
  const threadKey = currentWorkspace ?? "draft";
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  // 진행 중 턴이 속한 스레드 — 전역 1턴(서버 lock)이라 1개만
  const [busyThread, setBusyThread] = useState<string | null>(null);
  const busy = busyThread !== null;
  const [inputText, setInputText] = useState("");
  const [connected, setConnected] = useState(true);
  // 대화 다중화 — 스레드(캔버스) 태그가 붙은 상태로 보관하고 파생으로 소비:
  // 캔버스 전환 직후 fetch 완료 전 창에서 이전 캔버스의 대화 id/목록이
  // 새 캔버스 것으로 오인되는 stale 경로를 구조적으로 차단 (리뷰 확정).
  const [convState, setConvState] = useState<{
    thread: string;
    active: string | null;
    conversations: ConversationMeta[];
  } | null>(null);
  const conversations =
    convState?.thread === threadKey ? convState.conversations : [];
  const activeConv = convState?.thread === threadKey ? convState.active : null;

  // Claude 연결 상태 — `claude auth status --json` 기반이라 즉시·무료 (이슈 12 A).
  // 조회 실패(null)는 "모름"으로 두고 채팅을 막지 않는다 — 게이트가 오작동해
  // 멀쩡한 채팅을 잠그는 쪽이 401 왕복보다 나쁘다.
  const [authStatus, setAuthStatus] = useState<ClaudeAuthStatus | null>(null);
  // 이번 턴에 실제로 인증 실패를 겪었다 — 서버 기억(auth_failed)이 도착하기
  // 전에도 즉시 잠근다(상태 조회가 실패해도 잠금은 유지). 서버가 "이제 됨"을
  // 알려오면 함께 풀린다.
  const [authFailureSeen, setAuthFailureSeen] = useState(false);
  // 차단 조건 둘: (1) 로그인 자체가 안 됨, (2) **겪은 401의 기억**.
  // (2)가 없던 동안 만료 토큰(logged_in:true + 401)은 게이트를 그냥 통과했고
  // 사용자는 메시지를 보내고 나서야 복구 카드를 봤다(감사 우려 2).
  const authBlocked =
    authFailureSeen ||
    (authStatus !== null &&
      (!authStatus.logged_in || authStatus.auth_failed === true));

  const socketRef = useRef<ChatSocket | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  // 이번 턴에 클라가 덧붙인 **서버 로그에 없는** 메시지(인증 복구 카드·⚠️ 오류·
  // ⏹ 중단). done 직후의 히스토리 재동기화가 messages를 통째로 갈아끼우기 때문에
  // 여기 담아 두고 재동기화 뒤에 다시 얹는다.
  //
  // 이게 없으면: 401 → 복구 카드 append → done → 재동기화 → **카드 소멸**.
  // 이슈 12의 AuthRecoveryCard가 실제 401에서 안 보였던 진짜 이유다
  // (라이브 실측 시퀀스: error(auth_expired) 바로 뒤에 done이 온다).
  const stickyRef = useRef<ChatMessage[]>([]);

  const pushSticky = useCallback((msg: ChatMessage): void => {
    stickyRef.current = [...stickyRef.current, msg];
    setMessages((prev) => [...prev, msg]);
  }, []);
  // 마운트 1회 소켓 핸들러가 현재 스레드를 항상 참조하도록
  const threadKeyRef = useRef(threadKey);
  useEffect(() => {
    threadKeyRef.current = threadKey;
  });
  const activeConvRef = useRef(activeConv);
  useEffect(() => {
    activeConvRef.current = activeConv;
  });
  // callbackRef — 마운트 1회 소켓 핸들러가 최신 prop을 항상 참조하도록
  const onWorkspaceWrittenRef = useRef(onWorkspaceWritten);
  useEffect(() => {
    onWorkspaceWrittenRef.current = onWorkspaceWritten;
  });
  const onBacktestStartedRef = useRef(onBacktestStarted);
  useEffect(() => {
    onBacktestStartedRef.current = onBacktestStarted;
  });

  // setAuthStatus는 안정 참조 — deps 빈 useCallback이라 마운트 1회 소켓 핸들러가
  // 잡아도 안전하다(참조가 바뀌지 않아 effect가 재실행되지 않는다).
  const refreshAuthStatus = useCallback((): void => {
    getClaudeAuthStatus()
      .then((s) => {
        setAuthStatus(s);
        // 서버가 "실패 기억 없음"을 명시하면 로컬 잠금도 푼다 — 재연결·검증
        // 성공(verify)·토큰 저장이 백엔드 기억을 지우는 그 경로다.
        if (s.auth_failed === false) setAuthFailureSeen(false);
      })
      .catch(() => {
        // 조회 실패는 "모름" — 채팅을 막지 않는다
      });
  }, []);

  const openSocket = useCallback((): void => {
    const sock = connectChat(
      (event) => {
        const mine = eventTargetsThread(
          event,
          threadKeyRef.current,
          activeConvRef.current ?? undefined,
        );
        if (event.type === "assistant_text") {
          if (mine) setMessages((prev) => appendAssistantText(prev, event.text ?? ""));
        } else if (event.type === "action" && event.action) {
          const action = event.action;
          if (mine) setMessages((prev) => attachAction(prev, action));
          if (action.kind === "workspace_written" && action.namespace && action.name) {
            onWorkspaceWrittenRef.current(action.namespace, action.name);
          }
          if (mine && action.kind === "backtest_started") {
            onBacktestStartedRef.current?.({
              workspace: action.workspace ?? null,
            });
          }
        } else if (event.type === "done" || event.type === "cancelled" || event.type === "error") {
          // 턴 종료 후 늦게 도착하는 cancelled(완료-취소 동시 라운드 엣지)는
          // busyThread가 이미 null이라 무해 — 아래 로직 전부 멱등.
          setBusyThread(null);
          if (event.type === "error" && mine) {
            // 인증 실패는 원문(“API Error: 401 …”) 대신 복구 카드로 (이슈 12 C).
            // 판정은 백엔드가 실어 보낸 code — 문자열 파싱은 옛 서버용 폴백만.
            // 401이 assistant_text로만 흐르던 경로도 백엔드가 done 직전에
            // 코드 실린 error를 끼워 주므로 여기서 뒤늦게 훑을 필요가 없다.
            if (isAuthError(event)) {
              setAuthFailureSeen(true); // 다음 입력을 즉시 막는다 (401 왕복 제거)
              pushSticky({
                role: "system",
                text: "",
                actions: [],
                authFailure: true,
              });
              refreshAuthStatus(); // token_saved 최신화 → 재발 방지 안내 여부 결정
            } else {
              const base = event.message ?? "오류가 발생했습니다";
              pushSticky({ role: "assistant", text: `⚠️ ${base}`, actions: [] });
            }
          }
          if (event.type === "cancelled" && mine) {
            pushSticky({ role: "system", text: "⏹ 중단했어요", actions: [] });
          }
          // 완성된 턴을 서버 로그와 재동기화 (스레드 이탈-복귀 케이스 보정).
          // 서버 로그에 없는 클라 메시지(복구 카드·⚠️·⏹)는 stickyRef로 되얹는다 —
          // 인증 실패는 error 직후에 done이 오므로 그냥 덮으면 안내가 사라진다.
          if (mine && event.type === "done") {
            const key = threadKeyRef.current;
            const conv = activeConvRef.current;
            void getChatHistory(key, conv ?? undefined)
              .then((history) => {
                if (threadKeyRef.current !== key) return; // 전환됐으면 stale 응답 폐기
                if (activeConvRef.current !== conv) return;
                setMessages([
                  ...history.map((entry) => ({
                    role: entry.role,
                    text: entry.text,
                    actions: entry.actions ?? [],
                  })),
                  ...stickyRef.current,
                ]);
              })
              .catch(() => {});
            // 목록 메타(제목·시각) + 서버가 자동 생성한 대화 id 반영
            void listConversations(key)
              .then((listing) => {
                if (threadKeyRef.current !== key) return;
                setConvState({
                  thread: key,
                  active: listing.active,
                  conversations: listing.conversations,
                });
              })
              .catch(() => {});
          }
        }
      },
      (ok) => {
        // onStatus — 자동 재연결은 connectChat 내부(backoff). 끊기면 입력 복구.
        setConnected(ok);
        if (!ok) setBusyThread(null);
      },
    );
    socketRef.current = sock;
  }, [refreshAuthStatus, pushSticky]);

  // 스레드(캔버스) 전환 시 대화 목록 + 활성 대화 히스토리 로드.
  // 도착 전 창의 stale 참조는 convState의 thread 태그 파생이 차단한다.
  useEffect(() => {
    let cancelled = false;
    stickyRef.current = []; // 스레드가 바뀌면 이전 스레드의 클라 메시지는 무효
    listConversations(threadKey)
      .then(async (listing) => {
        if (cancelled) return;
        setConvState({
          thread: threadKey,
          active: listing.active,
          conversations: listing.conversations,
        });
        const history = await getChatHistory(
          threadKey,
          listing.active ?? undefined,
        );
        if (cancelled) return;
        setMessages(
          history.map((entry) => ({
            role: entry.role,
            text: entry.text,
            actions: entry.actions ?? [],
          })),
        );
      })
      .catch(() => {
        // 로드 실패는 빈 채팅으로 시작
        if (!cancelled) {
          setConvState({ thread: threadKey, active: null, conversations: [] });
          setMessages([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [threadKey]);

  // WS 연결은 마운트 1회 — openSocket/refreshAuthStatus는 안정 참조(useCallback)라
  // deps에 넣어도 재연결이 일어나지 않는다.
  useEffect(() => {
    openSocket();
    return () => {
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, [openSocket]);

  // 채팅 첫 진입 시 Claude 연결 1회 확인 (이슈 12 D) — 싼 조회라 기동 비용 없음.
  // 빈 채팅에 메시지를 쳤다가 401을 받는 왕복을 없앤다.
  // authRefreshKey가 바뀔 때(설정 모달을 닫고 온 순간)도 다시 읽는다 — 재연결이
  // 끝났으면 여기서 차단이 풀린다.
  useEffect(() => {
    refreshAuthStatus();
  }, [refreshAuthStatus, authRefreshKey]);

  // 메시지 추가 시 자동 스크롤
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function handleSend(text: string): void {
    const trimmed = text.trim();
    if (!trimmed || busy || !connected || authBlocked) return;
    stickyRef.current = []; // 새 턴 — 지난 턴의 경고·카드는 재동기화에서 되살리지 않는다
    setMessages((prev) => [
      ...prev,
      { role: "user", text: trimmed, actions: [] },
    ]);
    setBusyThread(threadKey);
    setInputText("");
    // 활성 대화 명시 — 없으면 서버가 자동 생성 (done 후 목록 재조회로 id 반영)
    socketRef.current?.send(trimmed, {
      workspace: threadKey,
      conversation: activeConv ?? undefined,
    });
  }

  // 복구 카드가 지금 화면에 있는가 — 배너와의 중복 노출을 가른다.
  const authCardVisible = messages.some((m) => m.authFailure);

  function handleCancel(): void {
    socketRef.current?.cancel();
  }

  // [＋ 새 대화] — 이전 대화는 목록에 남고, 새 대화가 활성(새 SDK 세션)이 된다.
  function handleNewConversation(): void {
    if (busy) return;
    const key = threadKey;
    createConversation(key)
      .then((meta) => {
        stickyRef.current = [];
        setMessages([]);
        setConvState((prev) => ({
          thread: key,
          active: meta.id,
          conversations: prev?.thread === key ? prev.conversations : [],
        }));
        return listConversations(key);
      })
      .then((listing) => {
        if (threadKeyRef.current !== key) return;
        setConvState({
          thread: key,
          active: listing.active,
          conversations: listing.conversations,
        });
      })
      .catch(() => {
        // 실패 무시 — 다음 send가 자동 생성으로 복구
      });
  }

  // 대화 선택 — 그 대화의 히스토리 로드, 다음 send는 그 대화의 세션ID로 재개.
  function handleSelectConversation(conversationId: string): void {
    if (busy || conversationId === activeConv) return;
    const key = threadKey;
    selectConversation(key, conversationId)
      .then(() => {
        setConvState((prev) =>
          prev?.thread === key
            ? { ...prev, active: conversationId }
            : { thread: key, active: conversationId, conversations: [] },
        );
        stickyRef.current = [];
        return getChatHistory(key, conversationId);
      })
      .then((history) => {
        if (threadKeyRef.current !== key) return;
        setMessages(
          history.map((entry) => ({
            role: entry.role,
            text: entry.text,
            actions: entry.actions ?? [],
          })),
        );
      })
      .catch(() => {});
  }

  // [🗑] — 현재 대화를 아카이브로 이동 (목록에서 제거).
  function handleDeleteConversation(): void {
    if (busy || activeConv === null) return;
    if (!window.confirm("현재 대화를 삭제할까요? (아카이브로 이동)")) return;
    const key = threadKey;
    deleteConversation(key, activeConv)
      .then(() => {
        stickyRef.current = [];
        setMessages([]);
        return listConversations(key);
      })
      .then((listing) => {
        if (threadKeyRef.current !== key) return;
        setConvState({
          thread: key,
          active: listing.active,
          conversations: listing.conversations,
        });
      })
      .catch(() => {});
  }

  function handleReconnect(): void {
    socketRef.current?.reconnectNow();
  }

  function handleOpenFromCard(
    namespace: string,
    name: string,
    action?: ChatAction,
  ): void {
    // AI가 새로 만든 캔버스(created=true)면 현재 대화를 그 캔버스로 먼저
    // 이동시켜 "열었더니 대화가 사라짐"을 없앤다 — 이동 후 캔버스 전환이
    // threadKey를 바꾸면 대화 fetch가 옮겨진 대화(active)를 그대로 이어 그린다.
    void openWorkspaceFromCard({
      namespace,
      name,
      action,
      fromWorkspace: threadKeyRef.current,
      conversationId: activeConvRef.current,
      open: onOpenWorkspace,
    });
  }

  function handleRestore(namespace: string, name: string): void {
    restoreSnapshot(namespace, name)
      .then((ok) => {
        if (ok) {
          setMessages((prev) => [
            ...prev,
            { role: "system", text: "↩️ 되돌렸어요", actions: [] },
          ]);
          onWorkspaceWritten(namespace, name);
        } else {
          setMessages((prev) => [
            ...prev,
            { role: "system", text: "되돌릴 스냅샷이 없어요", actions: [] },
          ]);
        }
      })
      .catch(() => {
        setMessages((prev) => [
          ...prev,
          { role: "system", text: "되돌리기 실패", actions: [] },
        ]);
      });
  }

  return (
    <div className={styles.panel}>
      {/* 헤더 */}
      <header className={styles.header}>
        <span className={styles.headerTitle}>AI 조수</span>
        <span className={styles.headerWorkspace} title="이 대화가 속한 캔버스">
          💬 {threadKey === "draft" ? "draft 캔버스" : threadKey}
        </span>
      </header>

      {/* 소유자 구독 공유 고지 (이슈 14 E항 · PRD 요구).
          대화 내용은 사용자별로 갈리지만 **Claude 자격은 하나**다 — 사용자별
          자격 주입 지점이 설계상 없고(ADR 0010 ①: API 키 비용 0원), 그 사실을
          모르면 "내 계정으로 쓰는 줄" 알게 된다. 그래서 패널 안에 상시로 둔다. */}
      <p className={styles.subscriptionNotice}>
        이 조수는 <strong>소유자의 Claude 구독</strong>으로 동작합니다 — 사용량이
        소유자 계정에 함께 잡힙니다. 대화 내용은 사용자별로 분리됩니다.
      </p>

      {/* 대화 목록 바 — 목록/새대화/삭제 (캔버스 스코프) */}
      <div className={styles.convBar}>
        <select
          className={styles.convSelect}
          value={activeConv ?? ""}
          onChange={(e) => handleSelectConversation(e.target.value)}
          disabled={busy}
          title="대화 선택 — 이전 대화는 세션이 이어집니다"
          aria-label="대화 선택"
        >
          {activeConv === null && (
            <option value="">새 대화 (첫 메시지로 시작)</option>
          )}
          {conversations.map((c) => (
            <option key={c.id} value={c.id}>
              {conversationLabel(c)}
            </option>
          ))}
        </select>
        <button
          type="button"
          className={styles.convButton}
          onClick={handleNewConversation}
          disabled={busy}
          title="새 대화 시작 (이전 대화는 목록에 남음)"
          aria-label="새 대화 시작"
        >
          ＋
        </button>
        <button
          type="button"
          className={styles.convButton}
          onClick={handleDeleteConversation}
          disabled={busy || activeConv === null}
          title="현재 대화 삭제 (아카이브로 이동)"
          aria-label="현재 대화 삭제"
        >
          🗑
        </button>
      </div>

      {/* Claude 연결 게이트 (이슈 12 D) — 401 왕복 전에 먼저 막고 안내.
          같은 화면에 복구 카드가 이미 떠 있으면(방금 401을 만난 자리) 배너는
          접는다 — 같은 [연결 복구] 버튼이 둘이 되면 어느 쪽을 눌러야 하는지가
          질문이 된다. 카드가 사라지는 경로(캔버스 전환·재진입)에서는 배너가
          다시 나와 입력이 왜 잠겼는지를 설명한다. */}
      {authBlocked && !authCardVisible && (
        <div
          className={styles.authBanner}
          role="status"
          aria-label="Claude 연결 안내"
        >
          <span>
            🔌{" "}
            {authStatus?.logged_in
              ? "Claude 연결이 만료된 것 같아요"
              : "Claude에 로그인돼 있지 않아요"}
            {authStatus?.detail ? ` — ${authStatus.detail}` : ""}
          </span>
          <button
            type="button"
            className={styles.authRecoverButton}
            onClick={onOpenSettings}
            aria-label="Claude 연결 복구"
          >
            연결 복구
          </button>
        </div>
      )}

      {/* 연결 끊김 배너 */}
      {!connected && (
        <div className={styles.reconnect}>
          연결 끊김 — 자동 재연결 중…{" "}
          <button type="button" onClick={handleReconnect}>
            지금 재연결
          </button>
        </div>
      )}

      {/* 다른 캔버스 스레드의 턴 진행 중 안내 */}
      {busyThread !== null && busyThread !== threadKey && (
        <div className={styles.reconnect}>
          💬 {busyThread} 캔버스의 턴이 진행 중…
        </div>
      )}

      {/* 메시지 목록 */}
      <div className={styles.messages}>
        {messages.map((msg, i) =>
          msg.authFailure ? (
            <AuthRecoveryCard
              key={i}
              tokenSaved={authStatus?.token_saved ?? false}
              onOpenSettings={onOpenSettings}
            />
          ) : (
            <MessageBubble
              key={i}
              message={msg}
              onOpenWorkspace={handleOpenFromCard}
              onRestore={handleRestore}
            />
          ),
        )}
        {busyThread === threadKey && (
          <div className={styles.busy}>
            생각 중…{" "}
            <button
              type="button"
              className={styles.cancelTurnButton}
              onClick={handleCancel}
              title="턴 즉시 중단"
            >
              ⏹ 중단
            </button>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* 빠른 질문 */}
      <div className={styles.quick}>
        {QUICK_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            className={styles.quickButton}
            onClick={() => handleSend(q)}
            disabled={busy || authBlocked}
          >
            {q}
          </button>
        ))}
      </div>

      {/* 입력폼 */}
      <form
        className={styles.inputRow}
        onSubmit={(e) => {
          e.preventDefault();
          handleSend(inputText);
        }}
      >
        {/* textarea인 이유 (감사 F-6): 단축키 목록이 `Shift+Enter 줄바꿈`을
            안내하는데 입력이 <input>이면 **줄바꿈 자체가 불가능**해 안내가
            거짓말이었다. 안내를 지우는 대신 입력을 고친 것은, AI에게 여러 줄로
            묻는 것(로그 붙여넣기·조건 나열)이 실제 수요이기 때문이다.
            Enter=전송 / Shift+Enter=줄바꿈은 아래 onKeyDown이 그대로 유지한다
            (textarea 기본 동작이 줄바꿈이라 Shift+Enter는 손댈 것이 없다). */}
        <textarea
          className={styles.input}
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          // 줄 수만큼 자란다(최대 6줄) — DOM 측정 없이 값에서 파생해 결정적.
          rows={Math.min(6, Math.max(2, inputText.split("\n").length))}
          aria-label="메시지 입력"
          placeholder={
            authBlocked
              ? "Claude 연결이 필요합니다 — [연결 복구]를 누르세요"
              : "메시지를 입력하세요… (Enter 전송 · Shift+Enter 줄바꿈)"
          }
          disabled={busy || authBlocked}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSend(inputText);
            }
          }}
        />
        <button
          type="submit"
          className={styles.sendButton}
          disabled={busy || authBlocked || !inputText.trim()}
        >
          전송
        </button>
      </form>
    </div>
  );
}

// ── 대화 라벨 ────────────────────────────────────────────────────────────────

/** 드롭다운 표시명 — 제목(첫 user 메시지) 또는 생성시각, 뒤에 갱신 시각. */
function conversationLabel(c: ConversationMeta): string {
  const title = c.title ?? "(빈 대화)";
  if (!c.updated_at) return title;
  const d = new Date(c.updated_at);
  const stamp = `${String(d.getMonth() + 1).padStart(2, "0")}/${String(
    d.getDate(),
  ).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(
    d.getMinutes(),
  ).padStart(2, "0")}`;
  return `${title} · ${stamp}`;
}

// ── 메시지 병합 헬퍼 ────────────────────────────────────────────────────────

function appendAssistantText(
  prev: ChatMessage[],
  text: string,
): ChatMessage[] {
  const last = prev[prev.length - 1];
  if (last?.role === "assistant") {
    const updated = { ...last, text: last.text ? last.text + "\n" + text : text };
    return [...prev.slice(0, -1), updated];
  }
  return [...prev, { role: "assistant", text, actions: [] }];
}

function attachAction(prev: ChatMessage[], action: ChatAction): ChatMessage[] {
  const last = prev[prev.length - 1];
  if (last?.role === "assistant") {
    const updated = { ...last, actions: [...last.actions, action] };
    return [...prev.slice(0, -1), updated];
  }
  return [
    ...prev,
    { role: "assistant", text: "", actions: [action] },
  ];
}

// ── 인증 실패 복구 카드 (이슈 12 C) ─────────────────────────────────────────

/** 401을 만난 자리에서 다음 행동을 알려 준다 — 원문 스택 대신 제목·원인·버튼. */
function AuthRecoveryCard({
  tokenSaved,
  onOpenSettings,
}: {
  tokenSaved: boolean;
  onOpenSettings: () => void;
}) {
  return (
    <div className={styles.authCard} role="alert">
      <strong className={styles.authCardTitle}>
        Claude 연결이 만료됐습니다
      </strong>
      <p className={styles.authCardBody}>
        AI 조수가 Claude에 접속하지 못했어요. 로그인 자격이 만료됐거나 해지된
        상태입니다.
      </p>
      {!tokenSaved && (
        <p className={styles.authCardBody}>
          장기 토큰을 저장하면 재발을 막습니다.
        </p>
      )}
      <button
        type="button"
        className={styles.authRecoverButton}
        onClick={onOpenSettings}
        aria-label="Claude 연결 복구"
      >
        연결 복구
      </button>
    </div>
  );
}

// ── 메시지 버블 ──────────────────────────────────────────────────────────────

function MessageBubble({
  message,
  onOpenWorkspace,
  onRestore,
}: {
  message: ChatMessage;
  onOpenWorkspace: (namespace: string, name: string, action?: ChatAction) => void;
  onRestore: (namespace: string, name: string) => void;
}) {
  const roleClass =
    message.role === "user"
      ? styles.user
      : message.role === "system"
        ? styles.systemMsg
        : styles.assistant;

  return (
    <div className={`${styles.messageRow} ${roleClass}`}>
      {message.text && (
        <div className={styles.bubble}>{message.text}</div>
      )}
      {message.actions.map((action, i) => (
        <ActionCard
          key={i}
          action={action}
          onOpenWorkspace={onOpenWorkspace}
          onRestore={onRestore}
        />
      ))}
    </div>
  );
}

// ── 노드 빌드 카드 (ADR 0015) ────────────────────────────────────────────────
// 채팅 로그의 action은 "요청이 있었다"는 사실만 담는다 — 현재 상태(대기/진행/
// 완료/실패)는 GET /node-builds/active가 진실원본이라, 카드가 스스로 조회해
// 그린다(재접속·새로고침 후에도 실상을 보여야 한다).

const STAGE_LABELS: Record<string, string> = {
  building: "구현 중",
  testing: "테스트 중",
  retrying: "재시도 중",
  merging: "머지 중",
};

/** 재시작 후 /health가 다시 살아날 때까지 — 1초 간격, 상한 90초. */
const HEALTH_POLL_MS = 1000;
const HEALTH_POLL_MAX = 90;

export function NodeBuildCard({
  buildId,
  title,
}: {
  buildId: string;
  title: string;
}) {
  const [snap, setSnap] = useState<NodeBuildSnapshot | null>(null);
  const [applying, setApplying] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback((): void => {
    getActiveNodeBuild()
      .then(setSnap)
      .catch(() => {
        // 조회 실패(재시작 중 등)는 "모름" — 마지막 상태를 유지한다
      });
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const mine = snap !== null && snap.build_id === buildId;
  const status = mine ? snap.status : null;

  // 진행 중에만 폴링 — 대기/최종 상태에서 서버를 두드릴 이유가 없다
  useEffect(() => {
    if (status !== "building") return;
    const t = window.setInterval(refresh, 5000);
    return () => window.clearInterval(t);
  }, [status, refresh]);

  const approve = (): void => {
    approveNodeBuild(buildId)
      .then(setSnap)
      .catch((e) => setNotice(`승인 실패: ${e instanceof Error ? e.message : e}`));
  };
  const reject = (): void => {
    rejectNodeBuild(buildId)
      .then(setSnap)
      .catch((e) => setNotice(`거절 실패: ${e instanceof Error ? e.message : e}`));
  };

  const apply = (): void => {
    setApplying(true);
    restartBackend()
      .then(() => {
        // 백엔드가 내려갔다 올라올 때까지 /health를 기다렸다가 새로고침 —
        // 새 프로세스의 카탈로그(새 노드 포함)를 프론트가 다시 읽게 한다.
        let tries = 0;
        const timer = window.setInterval(() => {
          tries += 1;
          fetch("/api/health")
            .then((r) => {
              if (r.ok && tries > 2) {
                window.clearInterval(timer);
                window.location.reload();
              }
            })
            .catch(() => {
              // 내려가 있는 동안 — 계속 대기
            });
          if (tries >= HEALTH_POLL_MAX) {
            window.clearInterval(timer);
            setApplying(false);
            setNotice(
              "자동 재시작을 확인하지 못했어요 — 백엔드를 수동으로 재시작해 주세요.",
            );
          }
        }, HEALTH_POLL_MS);
      })
      .catch((e) => {
        setApplying(false);
        setNotice(`재시작 요청 실패: ${e instanceof Error ? e.message : e}`);
      });
  };

  let body: JSX.Element;
  if (snap === null) {
    body = <span className={styles.actionLabel}>🔧 노드 빌드 요청: {title}</span>;
  } else if (!mine) {
    // 슬롯이 다른 빌드로 넘어갔다 — 이 카드는 지난 요청의 기록일 뿐
    body = (
      <span className={styles.actionLabel}>
        🔧 노드 빌드 요청: {title} (지난 요청)
      </span>
    );
  } else if (snap.status === "pending_approval") {
    body = (
      <>
        <span className={styles.actionLabel}>
          🔧 노드 빌드 요청: <strong>{title}</strong> — 개발 에이전트가 구현합니다
          (수 분 소요, 게이트 통과 시에만 반영)
        </span>
        <div className={styles.actionButtons}>
          <button type="button" className={styles.actionButton} onClick={approve}>
            승인
          </button>
          <button type="button" className={styles.actionButton} onClick={reject}>
            거절
          </button>
        </div>
      </>
    );
  } else if (snap.status === "building") {
    body = (
      <span className={styles.actionLabel}>
        ⏳ {title} — {STAGE_LABELS[snap.stage ?? "building"] ?? "진행 중"}…
        (테스트·경계 검사를 통과해야 반영됩니다)
      </span>
    );
  } else if (snap.status === "ready") {
    body = (
      <>
        <span className={styles.actionLabel}>
          ✅ {title} 준비됨{snap.commit ? ` (${snap.commit.slice(0, 8)})` : ""} —
          적용하면 백엔드가 재시작되고 새 노드가 카탈로그에 나타납니다
        </span>
        <div className={styles.actionButtons}>
          <button
            type="button"
            className={styles.actionButton}
            onClick={apply}
            disabled={applying}
          >
            {applying ? "재시작 중…" : "적용(재시작)"}
          </button>
        </div>
      </>
    );
  } else if (snap.status === "failed") {
    body = (
      <span className={styles.actionLabel}>
        ❌ {title} 빌드 실패 — 백로그에 자동 기안했어요
        {snap.error ? ` (${snap.error.slice(0, 300)})` : ""}
      </span>
    );
  } else {
    body = (
      <span className={styles.actionLabel}>🚫 {title} — 거절됨</span>
    );
  }

  return (
    <div className={styles.actionCard}>
      {body}
      {notice && <span className={styles.actionLabel}>{notice}</span>}
    </div>
  );
}

// ── 행동 카드 ────────────────────────────────────────────────────────────────

export function ActionCard({
  action,
  onOpenWorkspace,
  onRestore,
}: {
  action: ChatAction;
  /** workspace_written 카드에서만 쓰인다 — 다른 kind는 넘기지 않아도 된다.
   *  action을 함께 넘긴다 — 생성 카드(created=true)의 [열기]는 대화 동반
   *  이동(openWorkspaceFromCard)까지 해야 하기 때문. */
  onOpenWorkspace?: (namespace: string, name: string, action?: ChatAction) => void;
  onRestore?: (namespace: string, name: string) => void;
}) {
  if (action.kind === "workspace_written") {
    const ns = action.namespace ?? "";
    const name = action.name ?? "";
    const label = action.created ? "생성됨" : "수정됨";
    const displayName = ns === "draft" ? "draft 캔버스" : `${ns}/${name}`;
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          🛠 {displayName} {label}
        </span>
        <div className={styles.actionButtons}>
          <button
            type="button"
            className={styles.actionButton}
            onClick={() => onOpenWorkspace?.(ns, name, action)}
          >
            열기
          </button>
          {action.snapshot_saved && (
            <button
              type="button"
              className={styles.actionButton}
              onClick={() => onRestore?.(ns, name)}
              title="직전 스냅샷 상태로 복원 (AI 수정·사용자 저장 덮어쓰기가 백업을 공유)"
            >
              되돌리기
            </button>
          )}
        </div>
      </div>
    );
  }

  if (action.kind === "issue_created") {
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          📋 백로그 기안: {action.title ?? ""}
        </span>
      </div>
    );
  }

  if (action.kind === "backtest_result_read") {
    const at = action.at ? new Date(action.at).toLocaleString() : "";
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          📊 {action.workspace ?? "(외부 실행)"}의 {at} 실행 결과 읽음
        </span>
      </div>
    );
  }

  if (action.kind === "node_build_requested" && action.build_id) {
    return (
      <NodeBuildCard buildId={action.build_id} title={action.title ?? ""} />
    );
  }

  if (action.kind === "backtest_started") {
    // 결과가 아니라 시작 확인이다(Task C1) — 백테스트는 턴 밖 배경 스레드로
    // 넘어가 몇 분~몇십 분 계속 돈다. 여기서 결과(수익률·과최적화 경고)를
    // 지어내지 않는다 — 그건 연구실의 ActiveRunPanel이 완료 시점에 보여준다.
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          🧪 <code>{action.workspace ?? ""}</code>에서 백테스트 실행을
          시작했습니다 — 완료되면 연구실에서 결과를 확인하세요
        </span>
      </div>
    );
  }

  return null;
}
