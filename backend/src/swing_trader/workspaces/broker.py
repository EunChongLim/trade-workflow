"""WorkspaceBroker — in-process pub/sub for workspace upsert/delete events.

ADR 0007 결정 5번 — 별도 ``/ws/workspaces`` 채널로 워크스페이스 갱신을 push.
``WorkspaceStore.put``/``delete`` 성공 후 publish. WS 라우트가 subscribe → asyncio.Queue
로 받아 클라에 stream. 단일 프로세스 in-memory 가정 (1인용 도구).

threading.Lock으로 subscriber 변경 동시성 보호, ``loop.call_soon_threadsafe``로
worker thread → asyncio queue 안전 enqueue.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

EventType = Literal["workspace_upserted", "workspace_deleted"]


@dataclass(frozen=True)
class WorkspaceEvent:
    type: EventType
    namespace: str
    name: str
    updated_at: datetime

    def to_dict(self) -> dict:
        return {
            "type": self.type,
            "namespace": self.namespace,
            "name": self.name,
            "updated_at": self.updated_at.isoformat(),
        }


class WorkspaceBroker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # namespace prefix → [(queue, loop), ...]
        self._subs: dict[
            str, list[tuple[asyncio.Queue[WorkspaceEvent], asyncio.AbstractEventLoop]]
        ] = {}

    def subscribe(self, prefix: str) -> asyncio.Queue[WorkspaceEvent]:
        """async context에서 호출 — running loop를 capture."""
        queue: asyncio.Queue[WorkspaceEvent] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        with self._lock:
            self._subs.setdefault(prefix, []).append((queue, loop))
        return queue

    def unsubscribe(self, queue: asyncio.Queue[WorkspaceEvent]) -> None:
        with self._lock:
            for prefix in list(self._subs.keys()):
                self._subs[prefix] = [
                    (q, lp) for q, lp in self._subs[prefix] if q is not queue
                ]

    def publish(self, event: WorkspaceEvent) -> None:
        """동기 호출 가능 — worker thread에서도 안전 (loop.call_soon_threadsafe)."""
        with self._lock:
            subs = list(self._subs.get(event.namespace, []))
        for queue, loop in subs:
            loop.call_soon_threadsafe(queue.put_nowait, event)
