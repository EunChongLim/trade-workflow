"""WorkspaceStore — Claude–Canvas 협업 워크스페이스 저장소 (ADR 0007).

JSON 파일 트리 `.cache/workspaces/{namespace}/{name}.json` 영속. atomic write,
threading.Lock, 손상 회복은 `SettingsStore` 패턴 (settings.py)을 따른다 —
한 워크스페이스 손상이 다른 워크스페이스에 번지지 않도록 파일당 격리.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from ..nodes import PipelineSpec
from .broker import WorkspaceBroker, WorkspaceEvent

# Windows 예약 장치명 — 확장자를 붙여도(`CON.json`) *장치*로 해석된다.
# 워크스페이스 이름이 곧 파일명이라 여기 닿으면 open()이 예외가 아니라
# **행(hang)** 으로 끝난다(콘솔 입력 대기 / WinError 233). 플랫폼을 가리지 않고
# 거부한다 — Linux에서 만들어 둔 `CON.json`을 Windows에서 못 읽는 편이 더 나쁘다.
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def is_reserved_name(name: str) -> bool:
    """``name``이 Windows 예약 장치명인가 (대소문자 무시)."""
    return name.upper() in RESERVED_NAMES


# 네임스페이스 화이트리스트 — **단일 원천**. 채팅 도구(chat/wskey.py)와
# REST(api/workspaces.py)가 같은 객체를 import한다. 예전엔 두 곳에 따로
# 선언돼 있어 한쪽만 고치면 "AI는 저장되는데 화면은 404"가 났다.
#   user   = 사용자의 캔버스
#   claude = 외부 Claude Code 세션이 밀어 넣는 제안 (ADR 0007, 읽기 전용 협업)
#   ai     = 앱 내 AI의 실험실 (2026-08-22 연구실 설계) — AI가 자기 시행착오를
#            쌓는 기본 자리. 사용자 캔버스를 오염시키지 않기 위한 것이지 벽은
#            아니다 (AI는 user/*·draft도 계속 쓸 수 있다).
ALLOWED_NAMESPACES = frozenset({"user", "claude", "ai"})


class Workspace(BaseModel):
    namespace: str
    name: str
    spec: PipelineSpec
    label: str | None = None
    description: str | None = None
    created_at: datetime
    updated_at: datetime


class WorkspaceMeta(BaseModel):
    """LIST 응답용 — spec 페이로드 제외 (드롭다운 표시에 충분, ADR 0007 결정 2번)."""

    namespace: str
    name: str
    label: str | None = None
    description: str | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_workspace(cls, ws: "Workspace") -> "WorkspaceMeta":
        return cls(
            namespace=ws.namespace,
            name=ws.name,
            label=ws.label,
            description=ws.description,
            created_at=ws.created_at,
            updated_at=ws.updated_at,
        )


class WorkspaceStore:
    def __init__(
        self,
        root: Path,
        *,
        now_fn: Callable[[], datetime] | None = None,
        broker: WorkspaceBroker | None = None,
    ) -> None:
        self._root = Path(root)
        self._lock = threading.Lock()
        # 테스트 결정성 위해 시각 주입 옵션 — 호출자는 보통 기본값 사용.
        self._now: Callable[[], datetime] = now_fn or (
            lambda: datetime.now(timezone.utc)
        )
        # ADR 0007 결정 5번 — put/delete 후 broker.publish 호출 (None이면 skip).
        self._broker = broker

    def _path(self, namespace: str, name: str) -> Path:
        # API의 `validate_name`이 이미 걸러 주지만, 스토어에 직접 닿는 다른
        # 경로(AI 패널 도구 등)도 있어 여기서 한 번 더 막는다. 조용한 행보다
        # 시끄러운 예외가 낫다.
        if is_reserved_name(name):
            raise ValueError(f"Reserved device name: {name!r}")
        return self._root / namespace / f"{name}.json"

    def put(
        self,
        namespace: str,
        name: str,
        *,
        spec: PipelineSpec,
        label: str | None = None,
        description: str | None = None,
    ) -> Workspace:
        with self._lock:
            path = self._path(namespace, name)
            now = self._now()
            existing = self._read(path)
            created_at = existing.created_at if existing else now
            ws = Workspace(
                namespace=namespace,
                name=name,
                spec=spec,
                label=label,
                description=description,
                created_at=created_at,
                updated_at=now,
            )
            self._write(path, ws)
        # publish는 lock 밖에서 — broker는 자체 lock, 잠금 중첩 회피.
        if self._broker is not None:
            self._broker.publish(
                WorkspaceEvent(
                    type="workspace_upserted",
                    namespace=namespace,
                    name=name,
                    updated_at=ws.updated_at,
                )
            )
        return ws

    def get(self, namespace: str, name: str) -> Workspace | None:
        with self._lock:
            return self._read(self._path(namespace, name))

    def delete(self, namespace: str, name: str) -> bool:
        with self._lock:
            try:
                self._path(namespace, name).unlink()
                deleted = True
            except FileNotFoundError:
                deleted = False
        if deleted and self._broker is not None:
            self._broker.publish(
                WorkspaceEvent(
                    type="workspace_deleted",
                    namespace=namespace,
                    name=name,
                    updated_at=self._now(),
                )
            )
        return deleted

    def list(self, namespace: str) -> list[WorkspaceMeta]:
        """주어진 namespace의 워크스페이스 메타 반환 — 정렬은 파일명 오름차순.

        손상된 JSON 파일(또는 Workspace 검증 실패)은 *그 파일만* 건너뛰어
        다른 워크스페이스 LIST를 막지 않는다 (SettingsStore 회복 패턴).
        """
        with self._lock:
            ns_dir = self._root / namespace
            if not ns_dir.exists():
                return []
            results: list[WorkspaceMeta] = []
            for path in sorted(ns_dir.iterdir()):
                if not path.is_file() or path.suffix != ".json":
                    continue
                ws = self._read(path)
                if ws is None:
                    continue
                results.append(WorkspaceMeta.from_workspace(ws))
            return results

    def _read(self, path: Path) -> Workspace | None:
        try:
            raw = path.read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        try:
            return Workspace.model_validate(data)
        except Exception:
            return None

    def _write(self, path: Path, ws: Workspace) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(ws.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)
