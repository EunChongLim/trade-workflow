/** AI 패널 — 캔버스 옆 도킹 채팅 (ADR 0010). 메시지 스트림·행동 카드·빠른 질문. */

import { useEffect, useRef, useState } from "react";

import styles from "./ChatPanel.module.css";
import {
  connectChat,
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
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [inputText, setInputText] = useState("");
  const [connected, setConnected] = useState(true);

  const socketRef = useRef<ChatSocket | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const closedManuallyRef = useRef(false);
  // callbackRef — 마운트 1회 소켓 핸들러가 최신 prop을 항상 참조하도록
  const onWorkspaceWrittenRef = useRef(onWorkspaceWritten);
  useEffect(() => {
    onWorkspaceWrittenRef.current = onWorkspaceWritten;
  });

  // 히스토리 복원 + WS 연결
  useEffect(() => {
    let cancelled = false;

    getChatHistory()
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
        // 히스토리 로드 실패는 무시하고 빈 채팅으로 시작
      });

    openSocket();

    return () => {
      cancelled = true;
      closedManuallyRef.current = true;
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, []);

  // 메시지 추가 시 자동 스크롤
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function openSocket(): void {
    closedManuallyRef.current = false;
    const sock = connectChat(
      (event) => {
        if (event.type === "assistant_text") {
          setMessages((prev) => appendAssistantText(prev, event.text ?? ""));
        } else if (event.type === "action" && event.action) {
          const action = event.action;
          setMessages((prev) => attachAction(prev, action));
          if (action.kind === "workspace_written" && action.namespace && action.name) {
            onWorkspaceWrittenRef.current(action.namespace, action.name);
          }
        } else if (event.type === "done") {
          setBusy(false);
        } else if (event.type === "error") {
          setMessages((prev) => [
            ...prev,
            {
              role: "assistant",
              text: `⚠️ ${event.message ?? "오류가 발생했습니다"}`,
              actions: [],
            },
          ]);
          setBusy(false);
        }
      },
      () => {
        // onClose — 스트리밍 중 연결 끊겨도 입력 복구
        if (!closedManuallyRef.current) {
          setConnected(false);
          setBusy(false);
        }
      },
    );
    socketRef.current = sock;
    setConnected(true);
  }

  function handleSend(text: string): void {
    const trimmed = text.trim();
    if (!trimmed || busy || !connected) return;
    setMessages((prev) => [
      ...prev,
      { role: "user", text: trimmed, actions: [] },
    ]);
    setBusy(true);
    setInputText("");
    socketRef.current?.send(trimmed, { workspace: currentWorkspace });
  }

  function handleReset(): void {
    if (busy) return;
    resetChat()
      .then(() => {
        setMessages([]);
      })
      .catch(() => {
        // 실패 무시
      });
  }

  function handleReconnect(): void {
    socketRef.current?.close();
    socketRef.current = null;
    openSocket();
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
        <button
          type="button"
          className={styles.resetButton}
          onClick={handleReset}
          disabled={busy}
          title="새 대화 시작"
          aria-label="새 대화 시작"
        >
          ⟲
        </button>
      </header>

      {/* 연결 끊김 배너 */}
      {!connected && (
        <div className={styles.reconnect}>
          연결 끊김 —{" "}
          <button type="button" onClick={handleReconnect}>
            재연결
          </button>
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
        {busy && <div className={styles.busy}>생각 중…</div>}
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

  return null;
}
