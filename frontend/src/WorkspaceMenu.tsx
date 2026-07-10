/** Claude–Canvas 협업 — 헤더 워크스페이스 드롭다운 (ADR 0007, 그릴 1·4 결과).
 *
 *  두 그룹 (`내 캔버스 user/*` / `Claude 캔버스 claude/*`) + 상단에 현재 워크스페이스
 *  라벨 또는 *드래프트 (저장 안 됨)*. 항목 선택 시 onLoad, [내 캔버스로 저장] 버튼 시
 *  onSave (이름 prompt) 호출.
 */

import { useCallback, useEffect, useState } from "react";

import styles from "./WorkspaceMenu.module.css";
import {
  listWorkspaces,
  resolveSaveName,
  type WorkspaceMeta,
  type WorkspaceNamespace,
} from "./workspaces";

export interface WorkspaceRef {
  namespace: WorkspaceNamespace;
  name: string;
}

export interface WorkspaceMenuProps {
  currentWorkspace: WorkspaceRef | null;
  onLoad: (ref: WorkspaceRef) => void;
  onSave: (name: string) => void;
  /** 외부에서 LIST 새로고침을 트리거하는 키 — 저장/복제/삭제 후 ++ 하면 새로 fetch. */
  refreshKey?: number;
}

export function WorkspaceMenu({
  currentWorkspace,
  onLoad,
  onSave,
  refreshKey = 0,
}: WorkspaceMenuProps) {
  const [userEntries, setUserEntries] = useState<WorkspaceMeta[]>([]);
  const [claudeEntries, setClaudeEntries] = useState<WorkspaceMeta[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listWorkspaces("user"), listWorkspaces("claude")])
      .then(([u, c]) => {
        if (cancelled) return;
        setUserEntries(u);
        setClaudeEntries(c);
        setError(null);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  const handleSelect = useCallback(
    (value: string) => {
      if (!value) return; // "(드래프트)" 선택 무시
      const [namespace, name] = value.split("/", 2);
      if (
        (namespace === "user" || namespace === "claude") &&
        name &&
        name.length > 0
      ) {
        onLoad({ namespace, name });
      }
    },
    [onLoad],
  );

  const handleSaveClick = useCallback(() => {
    // 열린 user/* 워크스페이스 재저장이 기본 동선 — 기본값을 그 이름으로.
    // (claude/*는 read-only + 복제 동선이 따로 있어 기본값에 쓰지 않음)
    const currentUserName =
      currentWorkspace?.namespace === "user" ? currentWorkspace.name : null;
    const input = window.prompt(
      "워크스페이스 이름 (영문/숫자/_/-만 허용):",
      currentUserName ?? "h1",
    );
    const resolved = resolveSaveName(
      input,
      currentUserName,
      userEntries.map((w) => w.name),
    );
    if (resolved.kind === "cancelled") return;
    if (resolved.kind === "invalid") {
      window.alert("이름 규약 위반: 영문/숫자/_/-만 허용합니다.");
      return;
    }
    if (
      resolved.kind === "needs-confirm" &&
      !window.confirm(
        `기존 워크스페이스 '${resolved.name}'을(를) 덮어씁니다. 계속할까요?\n(직전 상태는 스냅샷으로 백업됩니다)`,
      )
    ) {
      return;
    }
    onSave(resolved.name);
  }, [onSave, currentWorkspace, userEntries]);

  const currentValue = currentWorkspace
    ? `${currentWorkspace.namespace}/${currentWorkspace.name}`
    : "";

  return (
    <div className={styles.menu}>
      <select
        className={styles.select}
        value={currentValue}
        onChange={(e) => handleSelect(e.target.value)}
        title={
          currentWorkspace
            ? `현재: ${currentValue}`
            : "드래프트 (저장 안 됨)"
        }
      >
        <option value="">— 드래프트 (저장 안 됨)</option>
        {userEntries.length > 0 && (
          <optgroup label={`내 캔버스 (${userEntries.length})`}>
            {userEntries.map((w) => (
              <option key={`user/${w.name}`} value={`user/${w.name}`}>
                {w.label ? `${w.name} — ${w.label}` : w.name}
              </option>
            ))}
          </optgroup>
        )}
        {claudeEntries.length > 0 && (
          <optgroup label={`Claude 캔버스 (${claudeEntries.length})`}>
            {claudeEntries.map((w) => (
              <option key={`claude/${w.name}`} value={`claude/${w.name}`}>
                {w.label ? `${w.name} — ${w.label}` : w.name}
              </option>
            ))}
          </optgroup>
        )}
      </select>
      <button
        type="button"
        className={styles.saveButton}
        onClick={handleSaveClick}
        title="현재 캔버스를 내 워크스페이스로 저장"
      >
        💾 저장
      </button>
      {error && (
        <span className={styles.error} title={error}>
          ⚠
        </span>
      )}
    </div>
  );
}
