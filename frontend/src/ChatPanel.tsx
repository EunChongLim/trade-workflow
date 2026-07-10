/** AI 패널 — 캔버스 옆 도킹 채팅 (ADR 0010). 메시지 스트림·행동 카드·빠른 질문. */

import { useEffect, useRef, useState } from "react";

import styles from "./ChatPanel.module.css";
import {
  connectChat,
  eventTargetsThread,
  getChatHistory,
  resetChat,
  restoreSnapshot,
  type ChatAction,
  type ChatSocket,
} from "./chat";

interface ChatMessage {
  role: "user" | "assistant" | "system";
  text: string;
  actions: ChatAction[];
}

interface Props {
  /** "ns/name" — user 턴 컨텍스트 */
  currentWorkspace?: string;
  /** 행동 카드 [열기] */
  onOpenWorkspace: (namespace: string, name: string) => void;
  /** AI 쓰기 → App 배지·새로고침 */
  onWorkspaceWritten: (namespace: string, name: string) => void;
}

const QUICK_QUESTIONS = [
  "방금 백테스트 결과 해석해줘",
  "이 워크플로우의 개선점을 알려줘",
];

export function ChatPanel({
  currentWorkspace,
  onOpenWorkspace,
  onWorkspaceWritten,
}: Props) {
  const threadKey = currentWorkspace ?? "draft";
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  // 진행 중 턴이 속한 스레드 — 전역 1턴(서버 lock)이라 1개만
  const [busyThread, setBusyThread] = useState<string | null>(null);
  const busy = busyThread !== null;
  const [inputText, setInputText] = useState("");
  const [connected, setConnected] = useState(true);

  const socketRef = useRef<ChatSocket | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  // 마운트 1회 소켓 핸들러가 현재 스레드를 항상 참조하도록
  const threadKeyRef = useRef(threadKey);
  useEffect(() => {
    threadKeyRef.current = threadKey;
  });
  // callbackRef — 마운트 1회 소켓 핸들러가 최신 prop을 항상 참조하도록
  const onWorkspaceWrittenRef = useRef(onWorkspaceWritten);
  useEffect(() => {
    onWorkspaceWrittenRef.current = onWorkspaceWritten;
  });

  function openSocket(): void {
    const sock = connectChat(
      (event) => {
        const mine = eventTargetsThread(event, threadKeyRef.current);
        if (event.type === "assistant_text") {
          if (mine) setMessages((prev) => appendAssistantText(prev, event.text ?? ""));
        } else if (event.type === "action" && event.action) {
          const action = event.action;
          if (mine) setMessages((prev) => attachAction(prev, action));
          if (action.kind === "workspace_written" && action.namespace && action.name) {
            onWorkspaceWrittenRef.current(action.namespace, action.name);
          }
        } else if (event.type === "done" || event.type === "cancelled" || event.type === "error") {
          // 턴 종료 후 늦게 도착하는 cancelled(완료-취소 동시 라운드 엣지)는
          // busyThread가 이미 null이라 무해 — 아래 로직 전부 멱등.
          setBusyThread(null);
          if (event.type === "error" && mine) {
            setMessages((prev) => [
              ...prev,
              { role: "assistant", text: `⚠️ ${event.message ?? "오류가 발생했습니다"}`, actions: [] },
            ]);
          }
          if (event.type === "cancelled" && mine) {
            setMessages((prev) => [
              ...prev,
              { role: "system", text: "⏹ 중단했어요", actions: [] },
            ]);
          }
          // 완성된 턴을 서버 로그와 재동기화 (스레드 이탈-복귀 케이스 보정)
          // (error/cancelled는 재동기화 안 함 — 직후 띄운 경고·중단 카드가 서버 로그에 없어 덮이면 사라지기 때문. 턴 중 이탈-복귀 갭은 다음 전환 시 자가 복구)
          if (mine && event.type === "done") {
            const key = threadKeyRef.current;
            void getChatHistory(key)
              .then((history) => {
                if (threadKeyRef.current !== key) return; // 전환됐으면 stale 응답 폐기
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
        }
      },
      (ok) => {
        // onStatus — 자동 재연결은 connectChat 내부(backoff). 끊기면 입력 복구.
        setConnected(ok);
        if (!ok) setBusyThread(null);
      },
    );
    socketRef.current = sock;
  }

  // 스레드(캔버스) 전환 시 해당 대화 로드
  useEffect(() => {
    let cancelled = false;
    getChatHistory(threadKey)
      .then((history) => {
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
        // 히스토리 로드 실패는 빈 채팅으로 시작
        if (!cancelled) setMessages([]);
      });
    return () => {
      cancelled = true;
    };
  }, [threadKey]);

  // WS 연결은 마운트 1회
  useEffect(() => {
    openSocket();
    return () => {
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, []);

  // 메시지 추가 시 자동 스크롤
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function handleSend(text: string): void {
    const trimmed = text.trim();
    if (!trimmed || busy || !connected) return;
    setMessages((prev) => [
      ...prev,
      { role: "user", text: trimmed, actions: [] },
    ]);
    setBusyThread(threadKey);
    setInputText("");
    socketRef.current?.send(trimmed, { workspace: threadKey });
  }

  function handleCancel(): void {
    socketRef.current?.cancel();
  }

  function handleReset(): void {
    if (busy) return;
    resetChat(threadKey)
      .then(() => {
        setMessages([]);
      })
      .catch(() => {
        // 실패 무시
      });
  }

  function handleReconnect(): void {
    socketRef.current?.reconnectNow();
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
        <button
          type="button"
          className={styles.resetButton}
          onClick={handleReset}
          disabled={busy}
          title="이 캔버스의 대화 초기화"
          aria-label="이 캔버스의 대화 초기화"
        >
          ⟲
        </button>
      </header>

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
        {messages.map((msg, i) => (
          <MessageBubble
            key={i}
            message={msg}
            onOpenWorkspace={onOpenWorkspace}
            onRestore={handleRestore}
          />
        ))}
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
            disabled={busy}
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
        <input
          className={styles.input}
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          placeholder="메시지를 입력하세요…"
          disabled={busy}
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
          disabled={busy || !inputText.trim()}
        >
          전송
        </button>
      </form>
    </div>
  );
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

// ── 메시지 버블 ──────────────────────────────────────────────────────────────

function MessageBubble({
  message,
  onOpenWorkspace,
  onRestore,
}: {
  message: ChatMessage;
  onOpenWorkspace: (namespace: string, name: string) => void;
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

// ── 행동 카드 ────────────────────────────────────────────────────────────────

function ActionCard({
  action,
  onOpenWorkspace,
  onRestore,
}: {
  action: ChatAction;
  onOpenWorkspace: (namespace: string, name: string) => void;
  onRestore: (namespace: string, name: string) => void;
}) {
  if (action.kind === "workspace_written") {
    const ns = action.namespace ?? "";
    const name = action.name ?? "";
    const label = action.created ? "생성됨" : "수정됨";
    return (
      <div className={styles.actionCard}>
        <span className={styles.actionLabel}>
          🛠 {ns}/{name} {label}
        </span>
        <div className={styles.actionButtons}>
          <button
            type="button"
            className={styles.actionButton}
            onClick={() => onOpenWorkspace(ns, name)}
          >
            열기
          </button>
          {action.snapshot_saved && (
            <button
              type="button"
              className={styles.actionButton}
              onClick={() => onRestore(ns, name)}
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

  return null;
}
