"""WorkspaceSnapshotStore — AI 쓰기 전 자동 백업·복원 (ADR 0010).

`.cache/workspace_snapshots/{ns}/{name}/{ts}-{seq}.json`에 Workspace 전문을 보관.
restore는 최신 스냅샷을 WorkspaceStore.put으로 되살리고 그 파일을 제거(pop)
— 반복 호출 = 단계별 undo. put 경유라 broker 이벤트가 발행돼 캔버스도 갱신.
파일명 ts는 Windows 호환을 위해 숫자만(`%Y%m%dT%H%M%S%f`, 콜론 금지).
seq는 같은 프로세스 안에서 동일 ts 틱 충돌을 막는 단조 증가 정수 — 재시작
간에는 ts가 충분히 전진하므로 seq 리셋은 무해하다.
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
        self._seq = 0  # 동일 ts 틱 내 파일명 충돌 방지 (Windows 마이크로초 해상도 보완)

    def _dir(self, namespace: str, name: str) -> Path:
        return self._root / namespace / name

    def save(self, workspace: Workspace) -> Path:
        """스냅샷을 저장하고 경로를 반환한다.

        호출자 계약: 신규 생성은 백업 대상 아님 — 기존 Workspace가 있을 때만 호출.
        """
        with self._lock:
            d = self._dir(workspace.namespace, workspace.name)
            d.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            self._seq += 1
            path = d / f"{ts}-{self._seq:06d}.json"
            path.write_text(workspace.model_dump_json(indent=2), encoding="utf-8")
            for old in sorted(d.glob("*.json"))[: -self._keep] if self._keep else []:
                old.unlink(missing_ok=True)
            return path

    def count(self, namespace: str, name: str) -> int:
        d = self._dir(namespace, name)
        return len(list(d.glob("*.json"))) if d.exists() else 0

    def restore(self, namespace: str, name: str, store: WorkspaceStore) -> bool:
        """최신 스냅샷을 복원(put — broker 이벤트로 캔버스도 갱신)하고 pop. 없으면 False.

        손상된 최신 파일은 unlink하고 다음(그 이전) 파일로 넘어간다.
        유효한 것을 찾으면 복원, 전부 손상이면 False (store.py _read 관용 패턴).
        """
        with self._lock:
            d = self._dir(namespace, name)
            files = sorted(d.glob("*.json")) if d.exists() else []
            if not files:
                return False
            ws: Workspace | None = None
            chosen: Path | None = None
            for candidate in reversed(files):
                try:
                    ws = Workspace.model_validate(
                        json.loads(candidate.read_text(encoding="utf-8"))
                    )
                    chosen = candidate
                    break
                except Exception:  # noqa: BLE001 — 손상 파일은 건너뛰기
                    candidate.unlink(missing_ok=True)
            if ws is None or chosen is None:
                return False
        store.put(namespace, name, spec=ws.spec, label=ws.label, description=ws.description)
        with self._lock:
            chosen.unlink(missing_ok=True)
        return True
