import { useEffect, useMemo, useRef, useState } from "react";

import styles from "./NodeSearchPopover.module.css";
import { CATEGORY_LABEL } from "./node-categories";
import { filterNodes } from "./node-search";
import { clampPopoverPosition } from "./popover-position";
import type { NodeMeta } from "./types";

export interface NodeSearchPopoverProps {
  library: NodeMeta[];
  /** 팝오버를 띄울 화면 좌표 (더블클릭 지점). */
  screenX: number;
  screenY: number;
  onPick: (node: NodeMeta) => void;
  onClose: () => void;
}

/** 캔버스 빈 곳 더블클릭 시 뜨는 노드 추가 팝오버.
 *  라이브러리 패널과 **같은 필터 함수**(node-search.ts)를 쓴다. */
export function NodeSearchPopover({
  library,
  screenX,
  screenY,
  onPick,
  onClose,
}: NodeSearchPopoverProps) {
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  // Esc 닫기 + 바깥 클릭 닫기 (기존 모달들의 Esc 패턴과 동일).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as globalThis.Node)) onClose();
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("mousedown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("mousedown", onDown);
    };
  }, [onClose]);

  const matches = useMemo(() => filterNodes(library, query), [library, query]);
  const position = clampPopoverPosition(
    screenX,
    screenY,
    window.innerWidth,
    window.innerHeight,
  );

  return (
    <div
      ref={rootRef}
      className={styles.popover}
      style={position}
      role="dialog"
      aria-label="노드 추가"
      onDoubleClick={(e) => e.stopPropagation()}
    >
      <input
        ref={inputRef}
        type="search"
        className={styles.input}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="노드 검색 — 이름·타입·설명"
        aria-label="노드 검색"
      />
      <div className={styles.list}>
        {matches.length === 0 ? (
          <p className={styles.empty}>검색 결과 없음</p>
        ) : (
          matches.map((node) => (
            <button
              key={node.type}
              type="button"
              className={styles.item}
              onClick={() => onPick(node)}
              title={node.description || node.type}
            >
              <span className={styles.itemName}>{node.display_name}</span>
              <span className={styles.itemCategory}>
                {CATEGORY_LABEL[node.category] ?? node.category}
              </span>
              <span className={styles.itemType}>{node.type}</span>
            </button>
          ))
        )}
      </div>
    </div>
  );
}
