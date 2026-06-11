"""ChatSessionManager — 캔버스 키별 대화 스레드 + 전역 1턴 직렬화 (스펙 2026-06-12 §2).

스레드별 로그: ``{log_dir}/{dir_key}/messages.jsonl``(append), 아카이브는
``{log_dir}/{dir_key}/archive/``. 동시 턴은 전역 asyncio.Lock 1개 — 1인 도구.
어댑터(AgentAdapter)는 주입 — 실 구현 agent.py, 테스트는 fake (ADR 0009 격리).

Lock 해제 보장: ``send``는 async generator — 소비자 ``aclose()`` 시 GeneratorExit
경로에서도 try/finally로 lock 해제 (기존 설계 유지).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .events import ChatEvent
from .wskey import DRAFT, dir_key, validate_workspace


class AgentAdapter(Protocol):
    def send(self, text: str, *, workspace: str) -> AsyncIterator[ChatEvent]: ...
    async def reset(self, workspace: str) -> None: ...


class ChatSessionManager:
    def __init__(self, adapter: AgentAdapter, *, log_dir: Path) -> None:
        self._adapter = adapter
        self._log_dir = Path(log_dir)
        self._lock = asyncio.Lock()
        self._migrate_legacy_root_log()

    def _migrate_legacy_root_log(self) -> None:
        """1회 마이그레이션 — 캔버스 스코프 이전의 전역 로그를 아카이브로 이동.

        어느 캔버스 대화인지 확정 불가라 특정 키로 옮기지 않는다 (스펙 §2).
        """
        legacy = self._log_dir / "messages.jsonl"
        if not legacy.exists():
            return
        archive = self._log_dir / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        try:
            legacy.rename(archive / f"legacy-{ts}.jsonl")
        except OSError:
            pass  # 이동 실패는 치명 아님 — 다음 기동에서 재시도

    def _thread_dir(self, workspace: str) -> Path:
        return self._log_dir / dir_key(workspace)

    def _log_path(self, workspace: str) -> Path:
        return self._thread_dir(workspace) / "messages.jsonl"

    async def send(
        self, text: str, context: dict[str, Any] | None = None
    ) -> AsyncIterator[ChatEvent]:
        workspace = (context or {}).get("workspace") or DRAFT
        try:
            validate_workspace(workspace)
        except ValueError as e:
            yield ChatEvent(type="error", message=str(e))
            return
        # lock 명시적 획득 — aclose() 시 finally로 보장 해제
        await self._lock.acquire()
        try:
            self._append(workspace, {"role": "user", "text": text})
            prompt = f"[현재 캔버스: {workspace}]\n{text}"
            collected_text: list[str] = []
            actions: list[dict] = []
            try:
                # 어댑터 스트림 명시적 정리 — 외부 제너레이터만 닫히는 엣지
                # (소비자 cancel이 첫 스텝 전 도달)에서도 GC에 안 매달린다
                async with aclosing(
                    self._adapter.send(prompt, workspace=workspace)
                ) as stream:
                    async for ev in stream:
                        if ev.type == "assistant_text" and ev.text:
                            collected_text.append(ev.text)
                        if ev.type == "action" and ev.action:
                            actions.append(ev.action)
                        yield ev
            except Exception as e:  # noqa: BLE001 — 어댑터 장애를 채팅 에러로 변환
                yield ChatEvent(type="error", message=str(e))
            finally:
                if collected_text or actions:
                    self._append(workspace, {"role": "assistant",
                                             "text": "\n".join(collected_text),
                                             "actions": actions})
        finally:
            self._lock.release()

    def history(self, workspace: str, limit: int = 200) -> list[dict]:
        validate_workspace(workspace)
        path = self._log_path(workspace)
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        result = []
        for line in lines[-limit:]:
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # 손상 라인은 store.py _read 관용 패턴으로 skip (JSONDecodeError ⊂ ValueError)
        return result

    async def reset(self, workspace: str) -> None:
        """해당 캔버스 스레드만 아카이브 + 어댑터 세션 초기화. 진행 중 턴 완료 대기."""
        validate_workspace(workspace)
        async with self._lock:
            await self._adapter.reset(workspace)
            path = self._log_path(workspace)
            if path.exists():
                archive = self._thread_dir(workspace) / "archive"
                archive.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
                path.rename(archive / f"messages-{ts}.jsonl")

    def _append(self, workspace: str, entry: dict) -> None:
        d = self._thread_dir(workspace)
        d.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(timezone.utc).isoformat(), **entry}
        with self._log_path(workspace).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
