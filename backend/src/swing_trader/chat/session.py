"""ChatSessionManager — 동시 1세션 직렬화 + 메시지 로그 영속 + 어댑터 중계.

로그는 ``{log_dir}/messages.jsonl``(append). 어댑터(AgentAdapter)는 주입 —
실 구현은 agent.py의 ClaudeAgentAdapter, 테스트는 fake (ADR 0009 격리 패턴).

Lock 해제 보장
--------------
``send``는 async generator이므로 소비자가 중간에 ``aclose()``하면 GeneratorExit가
발생한다. ``asyncio.Lock``의 ``async with`` 블록 안에서 yield 하면 aclose 시
``__aexit__``이 호출되므로 lock은 정상 해제된다. 하지만 명시성과 예외 경로 추적을
위해 ``acquire/release`` + ``try/finally``로 작성한다.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .events import ChatEvent


class AgentAdapter(Protocol):
    def send(self, text: str) -> AsyncIterator[ChatEvent]: ...
    async def reset(self) -> None: ...


class ChatSessionManager:
    def __init__(self, adapter: AgentAdapter, *, log_dir: Path) -> None:
        self._adapter = adapter
        self._log_dir = Path(log_dir)
        self._log_path = self._log_dir / "messages.jsonl"
        self._lock = asyncio.Lock()

    async def send(
        self, text: str, context: dict[str, Any] | None = None
    ) -> AsyncIterator[ChatEvent]:
        # lock 명시적 획득 — aclose() 시 finally로 보장 해제
        await self._lock.acquire()
        try:
            self._append({"role": "user", "text": text})
            prompt = text
            if context and context.get("workspace"):
                prompt = f"[현재 캔버스: {context['workspace']}]\n{text}"
            collected_text: list[str] = []
            actions: list[dict] = []
            try:
                async for ev in self._adapter.send(prompt):
                    if ev.type == "assistant_text" and ev.text:
                        collected_text.append(ev.text)
                    if ev.type == "action" and ev.action:
                        actions.append(ev.action)
                    yield ev
            except Exception as e:  # noqa: BLE001 — 어댑터 장애를 채팅 에러로 변환
                yield ChatEvent(type="error", message=str(e))
            finally:
                if collected_text or actions:
                    self._append({"role": "assistant",
                                  "text": "\n".join(collected_text), "actions": actions})
        finally:
            self._lock.release()

    def history(self, limit: int = 200) -> list[dict]:
        if not self._log_path.exists():
            return []
        lines = self._log_path.read_text(encoding="utf-8").splitlines()
        result = []
        for line in lines[-limit:]:
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # 손상 라인은 store.py _read 관용 패턴으로 skip (JSONDecodeError ⊂ ValueError)
        return result

    async def reset(self) -> None:
        """현재 세션을 아카이브하고 어댑터를 초기화한다.

        진행 중 턴이 끝날 때까지 대기 — lock으로 직렬화하여 고아 로그 방지.
        """
        async with self._lock:
            await self._adapter.reset()
            if self._log_path.exists():
                archive = self._log_dir / "archive"
                archive.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
                self._log_path.rename(archive / f"messages-{ts}.jsonl")

    def _append(self, entry: dict) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(timezone.utc).isoformat(), **entry}
        with self._log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
