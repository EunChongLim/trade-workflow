"""WorkspaceSnapshotStore — AI 쓰기 전 자동 백업·복원 (ADR 0010).

`.cache/workspace_snapshots/{ns}/{name}/{ts}.json`에 Workspace 전문을 보관.
restore는 최신 스냅샷을 WorkspaceStore.put으로 되살리고 그 파일을 제거(pop)
— 반복 호출 = 단계별 undo. put 경유라 broker 이벤트가 발행돼 캔버스도 갱신.
파일명 ts는 Windows 호환을 위해 숫자만(`%Y%m%dT%H%M%S%f`, 콜론 금지).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..workspaces import Workspace, WorkspaceStore


class WorkspaceSnapshotStore:
    def __init__(self, root: Path, *, keep: int = 20) -> None:
        self._root = Path(root)
        self._keep = keep
        self._lock = threading.Lock()

    def _dir(self, namespace: str, name: str) -> Path:
        return self._root / namespace / name

    def save(self, workspace: Workspace) -> Path:
        with self._lock:
            d = self._dir(workspace.namespace, workspace.name)
            d.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            path = d / f"{ts}.json"
            path.write_text(workspace.model_dump_json(indent=2), encoding="utf-8")
            for old in sorted(d.glob("*.json"))[: -self._keep] if self._keep else []:
                old.unlink(missing_ok=True)
            return path

    def count(self, namespace: str, name: str) -> int:
        d = self._dir(namespace, name)
        return len(list(d.glob("*.json"))) if d.exists() else 0

    def restore(self, namespace: str, name: str, store: WorkspaceStore) -> bool:
        """최신 스냅샷을 복원(put — broker 이벤트로 캔버스도 갱신)하고 pop. 없으면 False."""
        with self._lock:
            d = self._dir(namespace, name)
            files = sorted(d.glob("*.json")) if d.exists() else []
            if not files:
                return False
            latest = files[-1]
            ws = Workspace.model_validate(json.loads(latest.read_text(encoding="utf-8")))
        store.put(namespace, name, spec=ws.spec, label=ws.label, description=ws.description)
        with self._lock:
            latest.unlink(missing_ok=True)
        return True
