/** 모달 크롬 — `role="dialog"` 골격에 붙는 **공통 거동 한 벌** (프론트 감사 F-3·F-4).
 *
 *  전수 테스트에서 포커스 트랩이 `ShortcutsModal`·`UsersModal` **2개에만**
 *  있었다. 나머지(`Settings`·`Autotrade`·`NodeInfo`·`RunHistory`)는 Tab 몇 번에
 *  모달 밖 라이브러리 패널까지 빠져나갔다 — 모달이 화면을 덮고 있는데 키보드는
 *  이미 뒤쪽 화면을 만지고 있었다는 뜻이다.
 *
 *  고치는 방법은 "네 벌 더 복사"가 아니다. `ShortcutsModal`이 참고 구현으로
 *  만들어졌으니(이슈 02 E항) **그 구현을 여기로 옮기고 전부 이걸 부른다**.
 *
 *  ## 왜 열린 모달을 전역에 등록하는가 (F-4)
 *
 *  `App`은 전역 단축키(`?`·Ctrl+Z…)를 자기가 아는 모달 상태로만 껐다. 그런데
 *  `NodeInfoModal`은 `LibraryPanel`이 소유해서 `App`의 `modalOpen` 계산에
 *  아예 없었고, 노드 정보를 띄운 채 `?`를 누르면 단축키 모달이 그 위에 겹쳐
 *  열렸다(dialog 2개 동시). "누가 누구의 상태를 아느냐"에 기대는 대신,
 *  **모달 자신이 열려 있다고 등록**하고 `App`은 그 수를 본다. 앞으로 어디에
 *  모달을 만들어도 이 훅만 부르면 단축키가 자동으로 잠긴다.
 */

import { useCallback, useEffect, useSyncExternalStore } from "react";

/** 포커스 가능한 요소 — 포커스 트랩 순환 대상. */
const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** 지금 열려 있는 모달들. 값은 모달 인스턴스마다 하나씩 만드는 토큰. */
const openModals = new Set<object>();
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of [...listeners]) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function openCount(): number {
  return openModals.size;
}

/** 화면 어딘가에 모달이 열려 있는가 — 전역 단축키를 잠그는 판정 (F-4). */
export function useAnyModalOpen(): boolean {
  return useSyncExternalStore(subscribe, openCount, openCount) > 0;
}

export interface ModalChromeOptions {
  /** 모달이 떠 있는가. `false`면 아무것도 걸지 않는다. */
  open: boolean;
  onClose: () => void;
  /** `role="dialog"` 요소 — 트랩의 경계이자 포커스 대상 탐색 범위. */
  dialogRef: { current: HTMLElement | null };
}

/**
 * Esc 닫기 + 포커스 트랩 + 포커스 복원 + 열림 등록.
 *
 * `ShortcutsModal`의 참고 구현을 그대로 옮긴 것이라 거동은 동일하다:
 * 열릴 때 첫 포커스 대상으로 이동하고, Tab/Shift+Tab이 모달 안에서 순환하며,
 * 닫히면 열기 전에 포커스가 있던 곳(보통 헤더 버튼)으로 되돌아간다.
 */
export function useModalChrome({ open, onClose, dialogRef }: ModalChromeOptions): void {
  const focusables = useCallback(
    () => Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []),
    [dialogRef],
  );

  useEffect(() => {
    if (!open) return;
    // 열려 있다고 알린다 — App의 전역 단축키가 이걸 보고 잠근다 (F-4).
    const token = {};
    openModals.add(token);
    emit();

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
      openModals.delete(token);
      emit();
      restoreTo?.focus?.();
    };
  }, [open, onClose, focusables, dialogRef]);
}
