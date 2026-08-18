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
  /** 열려 있는 user/* 워크스페이스 삭제 — 확인 절차는 이 컴포넌트가 마친 뒤 호출. */
  onDelete: (ref: WorkspaceRef) => void;
  /** 외부에서 LIST 새로고침을 트리거하는 키 — 저장/복제/삭제 후 ++ 하면 새로 fetch. */
  refreshKey?: number;
}

export function WorkspaceMenu({
  currentWorkspace,
  onLoad,
  onSave,
  onDelete,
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

  // 삭제 가능한 건 **열려 있는 user/\* 하나**뿐이다.
  //
  //  - draft: 서버에 없는 것이라 지울 대상이 없다.
  //  - claude/\*: read-only. 백엔드 DELETE는 막지 않지만(ADR 0007 결정 4번 —
  //    1인용 신뢰 모델, 정책 강제는 UI 차원), 그래서 **UI가 판정점**이다.
  //    같은 read-only 면(드래그 불가·fieldset disabled·삭제 버튼 0개)에
  //    이 버튼도 맞춘다. 지우고 싶으면 [내 캔버스로 복제] 후 그 사본을 지운다.
  const deleteBlockedReason =
    currentWorkspace === null
      ? "드래프트는 저장된 적이 없어 삭제할 것이 없습니다 — 지울 캔버스를 먼저 여세요"
      : currentWorkspace.namespace === "claude"
        ? "Claude 캔버스는 read-only입니다 — 앱에서 삭제할 수 없습니다"
        : null;

  const handleDeleteClick = useCallback(() => {
    if (currentWorkspace === null || currentWorkspace.namespace !== "user") return;
    const label = `${currentWorkspace.namespace}/${currentWorkspace.name}`;
    const ok = window.confirm(
      `'${label}' 워크스페이스를 삭제합니다. 되돌릴 수 없습니다.\n\n` +
        `· 지워지는 것: 서버에 저장된 이 캔버스의 노드·엣지 구성\n` +
        `· 남는 것: 이 캔버스로 실행한 이력과 AI 대화 (실행 이력에서 계속 열람 가능)\n` +
        `· 지금 열려 있는 캔버스라 화면의 캔버스도 함께 비워집니다\n\n` +
        `계속할까요?`,
    );
    if (!ok) return;
    onDelete(currentWorkspace);
  }, [currentWorkspace, onDelete]);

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
      <button
        type="button"
        className={styles.deleteButton}
        onClick={handleDeleteClick}
        disabled={deleteBlockedReason !== null}
        title={
          deleteBlockedReason ??
          `'${currentValue}' 삭제 — 서버에 저장된 캔버스 구성을 지웁니다 (되돌리기 없음)`
        }
        aria-label="워크스페이스 삭제"
      >
        🗑 삭제
      </button>
      {error && (
        <span className={styles.error} title={error}>
          ⚠
        </span>
      )}
    </div>
  );
}
