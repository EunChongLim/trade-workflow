import { useCallback, useEffect, useRef } from "react";

import styles from "./ShortcutsModal.module.css";

interface ShortcutRow {
  keys: string[];
  description: string;
}

interface ShortcutGroup {
  title: string;
  rows: ShortcutRow[];
}

// 화면 한 장에 다 보이게 — 기존 Esc/Delete/Enter까지 포함 (이슈 02 E항).
const GROUPS: ShortcutGroup[] = [
  {
    title: "편집",
    rows: [
      {
        keys: ["Ctrl/⌘", "Z"],
        description:
          "되돌리기 — 노드·엣지 구조 변경 단위. 그 사이의 파라미터 수정도 함께 되돌아갑니다",
      },
      { keys: ["Ctrl/⌘", "Shift", "Z"], description: "다시 실행" },
      { keys: ["Ctrl", "Y"], description: "다시 실행 (대체 키)" },
      { keys: ["Ctrl/⌘", "D"], description: "선택 노드 복제 (+40px)" },
      {
        keys: ["Ctrl/⌘", "C"],
        description:
          "선택 노드 복사 (앱 내 클립보드) — 복사한 노드는 캔버스를 바꿔도 유지됩니다",
      },
      { keys: ["Ctrl/⌘", "V"], description: "붙여넣기" },
      { keys: ["Delete"], description: "선택 노드·엣지 삭제" },
      { keys: ["Backspace"], description: "선택 노드·엣지 삭제 (Delete와 동일)" },
    ],
  },
  {
    title: "캔버스",
    rows: [
      { keys: ["더블클릭"], description: "빈 곳에 노드 추가 (검색 팝오버)" },
      { keys: ["드래그"], description: "라이브러리 카드를 캔버스로 끌어 추가" },
      { keys: ["Esc"], description: "팝오버 닫기 · 검색어 비우기" },
    ],
  },
  {
    title: "모달 · 패널",
    rows: [
      { keys: ["?"], description: "이 단축키 목록 열기" },
      { keys: ["Esc"], description: "열린 모달 닫기" },
      { keys: ["Enter"], description: "AI 조수 메시지 전송 (Shift+Enter 줄바꿈)" },
    ],
  },
];

/** 포커스 가능한 요소 — 포커스 트랩 순환 대상. */
const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface ShortcutsModalProps {
  open: boolean;
  onClose: () => void;
}

export function ShortcutsModal({ open, onClose }: ShortcutsModalProps) {
  const dialogRef = useRef<HTMLDivElement | null>(null);

  const focusables = useCallback(
    () =>
      Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []),
    [],
  );

  // Esc 닫기(기존 모달 패턴) + 포커스 트랩 — 다른 모달의 참고 구현.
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

  if (!open) return null;

  return (
    <div className={styles.backdrop} onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label="단축키"
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <span className={styles.title}>단축키</span>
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
          {GROUPS.map((group) => (
            <section key={group.title} className={styles.section}>
              <h4 className={styles.sectionTitle}>{group.title}</h4>
              <table className={styles.table}>
                <tbody>
                  {group.rows.map((row) => (
                    <tr key={`${group.title}-${row.keys.join("+")}-${row.description}`}>
                      <td className={styles.keyCell}>
                        {row.keys.map((k, i) => (
                          <span key={k}>
                            {i > 0 && <span className={styles.plus}>+</span>}
                            <kbd className={styles.kbd}>{k}</kbd>
                          </span>
                        ))}
                      </td>
                      <td className={styles.descCell}>{row.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}
