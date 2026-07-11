import { useEffect, useState } from "react";

import { ApiCallError, getSettings, putSettings } from "./api";
import { chatModelOptions } from "./chat-models";
import styles from "./SettingsModal.module.css";

export interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
}

export function SettingsModal({ open, onClose }: SettingsModalProps) {
  const [value, setValue] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [turnTimeout, setTurnTimeout] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
    };
  }, [open]);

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
