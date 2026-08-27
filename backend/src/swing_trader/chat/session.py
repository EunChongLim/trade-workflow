"""ChatSessionManager — 캔버스 키별 대화 목록 + 전역 1턴 직렬화.

캔버스 스레드 1개 고정(스펙 2026-06-12 §2)에서 **대화 다중화**로 확장
(.scratch/ai-panel-conversations/01): 캔버스 키당 N개 대화, 각 대화는
``{log_dir}/{dir_key}/conversations/{conv_id}/messages.jsonl``에 영속되고
SDK resume 세션(agent_session.json)도 대화 단위로 갈린다(어댑터 소유).
활성 대화 포인터는 ``{dir_key}/active.json``.

동시 턴은 전역 asyncio.Lock 1개 — 1인 도구. 어댑터(AgentAdapter)는 주입 —
실 구현 agent.py, 테스트는 fake (ADR 0009 격리).

Lock 해제 보장: ``send``는 async generator — 소비자 ``aclose()`` 시 GeneratorExit
경로에서도 try/finally로 lock 해제 (기존 설계 유지).
"""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .auth import (
    AUTH_FAILURE_MEMO,
    AUTH_ERROR_CODE,
    AuthFailureMemo,
    classify_auth_failure,
    classify_auth_failure_text,
)
from .clock import monotonic_now, stamp
from .events import ChatEvent
from .wskey import DRAFT, NAME_PATTERN, dir_key, validate_workspace

_TITLE_MAX = 40
# 인증 실패를 만난 자리에서 띄울 한 줄 원인 (이슈 12 C — 원문 대신 구조화 안내).
_AUTH_ERROR_MESSAGE = "Claude 연결이 만료됐거나 로그인되지 않았습니다"


class AgentAdapter(Protocol):
    def send(
        self, text: str, *, workspace: str, conversation: str
    ) -> AsyncIterator[ChatEvent]: ...
    async def reset(self, workspace: str, conversation: str | None = None) -> None: ...


def _validate_conversation_id(conversation_id: str) -> None:
    """클라이언트 입력 대화 id — NAME_PATTERN으로 path traversal 가드."""
    if not NAME_PATTERN.fullmatch(conversation_id):
        raise ValueError(
            f"대화 id {conversation_id!r}는 [a-zA-Z0-9_-]+ 형식이어야 한다"
        )


class ChatSessionManager:
    def __init__(
        self,
        adapter: AgentAdapter,
        *,
        log_dir: Path,
        auth_memo: AuthFailureMemo | None = None,
    ) -> None:
        self._adapter = adapter
        self._log_dir = Path(log_dir)
        # 인증 실패를 겪었다는 사실을 남길 곳 — 다음 진입의 입력 차단 게이트가
        # 이걸 읽는다(감사 우려 2). 기록은 **인증으로 분류된 실패**에서만 —
        # 타임아웃·검증 실패로 채팅이 잠기면 안 된다. 근거는 AuthFailureMemo 독스트링.
        self._auth_memo = auth_memo or AUTH_FAILURE_MEMO
        self._lock = asyncio.Lock()
        self._migrate_legacy_root_log()
        self._migrate_single_thread_layout()

    # ── 마이그레이션 ─────────────────────────────────────────────────────────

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

    def _migrate_single_thread_layout(self) -> None:
        """1회 마이그레이션 — 캔버스당 단일 스레드를 첫 대화로 승격.

        ``{dir_key}/messages.jsonl``(+``agent_session.json``)을
        ``conversations/{새id}/``로 이동하고 active로 지정 — 기존 대화·SDK
        세션 연속성 보존. 전제: log_dir == state_dir (prod 배선 ``.cache/chat``
        동일). 분리 배선이면 세션 포인터만 남고 대화 로그만 이동(비치명).
        """
        if not self._log_dir.exists():
            return
        for d in self._log_dir.iterdir():
            if not d.is_dir() or d.name == "archive":
                continue
            legacy_log = d / "messages.jsonl"
            if not legacy_log.exists():
                continue
            cid = self._new_conversation_id()
            conv_dir = d / "conversations" / cid
            conv_dir.mkdir(parents=True, exist_ok=True)
            try:
                legacy_log.rename(conv_dir / "messages.jsonl")
                legacy_session = d / "agent_session.json"
                if legacy_session.exists():
                    legacy_session.rename(conv_dir / "agent_session.json")
                (d / "active.json").write_text(
                    json.dumps({"conversation_id": cid}), encoding="utf-8"
                )
            except OSError:
                pass  # 잠긴 파일 등 — 다음 기동에서 재시도

    # ── 경로 ─────────────────────────────────────────────────────────────────

    def _thread_dir(self, workspace: str) -> Path:
        return self._log_dir / dir_key(workspace)

    def _conv_dir(self, workspace: str, conversation_id: str) -> Path:
        return self._thread_dir(workspace) / "conversations" / conversation_id

    def _log_path(self, workspace: str, conversation_id: str) -> Path:
        return self._conv_dir(workspace, conversation_id) / "messages.jsonl"

    def _active_path(self, workspace: str) -> Path:
        return self._thread_dir(workspace) / "active.json"

    @staticmethod
    def _new_conversation_id() -> str:
        """``c{단조 타임스탬프}-{랜덤 6자리}`` — 대화 디렉토리명 = 정체성.

        타임스탬프만으로는 Windows 시계 해상도에서 같은 틱의 두 대화가 같은 id를
        가져 히스토리가 섞였다(.scratch/product-benchmark/issues/10). 접두는
        MonotonicClock이라 프로세스 안에서 이미 고유하고, 랜덤 접미는 프로세스 간
        (재시작·다중 워커) 충돌까지 막는다. 고정폭 접두 유지 =
        **사전식 정렬이 곧 시간순**(목록 정렬이 의존하는 성질).

        옛 형식(``c{ts}``, 접미 없음)도 NAME_PATTERN을 통과하므로 그대로 읽힌다.
        """
        return f"c{stamp()}-{secrets.token_hex(3)}"

    # ── 대화 CRUD ────────────────────────────────────────────────────────────

    def active_conversation(self, workspace: str) -> str | None:
        """활성 대화 id — 포인터가 가리키는 대화 디렉토리가 실존할 때만."""
        validate_workspace(workspace)
        try:
            data = json.loads(
                self._active_path(workspace).read_text(encoding="utf-8")
            )
            cid = data.get("conversation_id")
        except (FileNotFoundError, ValueError, OSError):
            return None
        if not isinstance(cid, str) or not NAME_PATTERN.fullmatch(cid):
            return None
        return cid if self._conv_dir(workspace, cid).exists() else None

    def _set_active(self, workspace: str, conversation_id: str | None) -> None:
        path = self._active_path(workspace)
        path.parent.mkdir(parents=True, exist_ok=True)
        if conversation_id is None:
            path.unlink(missing_ok=True)
            return
        path.write_text(
            json.dumps({"conversation_id": conversation_id}), encoding="utf-8"
        )

    def create_conversation(self, workspace: str) -> dict:
        """새 대화 생성 + active 지정 — [새 대화] 액션의 실체."""
        validate_workspace(workspace)
        cid = self._new_conversation_id()
        self._conv_dir(workspace, cid).mkdir(parents=True, exist_ok=True)
        self._set_active(workspace, cid)
        return self._conversation_meta(workspace, cid)

    def select_conversation(self, workspace: str, conversation_id: str) -> dict:
        """이전 대화를 active로 — 다음 send가 그 대화의 세션으로 resume된다."""
        validate_workspace(workspace)
        _validate_conversation_id(conversation_id)
        if not self._conv_dir(workspace, conversation_id).exists():
            raise ValueError(f"대화 {conversation_id!r}를 찾을 수 없다")
        self._set_active(workspace, conversation_id)
        return self._conversation_meta(workspace, conversation_id)

    async def delete_conversation(self, workspace: str, conversation_id: str) -> None:
        """대화를 archive/로 이동 — active였다면 포인터 해제. 어댑터 세션도 정리.

        순서 계약(리뷰 확정 결함 수리): **move가 먼저** — 이동 실패(Windows 파일
        잠금 등 OSError)는 그대로 전파하되 세션·포인터·목록 상태를 불변으로 남긴다
        (어댑터 reset이 선행하면 실패 시 resume 컨텍스트만 조용히 소실).
        active 판정도 move 전에 — 이동 후 존재 검사로는 항상 불발(스테일 포인터 잔존).
        """
        validate_workspace(workspace)
        _validate_conversation_id(conversation_id)
        conv_dir = self._conv_dir(workspace, conversation_id)
        if not conv_dir.exists():
            raise ValueError(f"대화 {conversation_id!r}를 찾을 수 없다")
        async with self._lock:
            was_active = self.active_conversation(workspace) == conversation_id
            archive = self._thread_dir(workspace) / "archive"
            archive.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            shutil.move(str(conv_dir), str(archive / f"{conversation_id}-{ts}"))
            # move 성공 후에만 — 세션 파일은 conv_dir와 함께 이동됐으므로
            # (prod: log_dir == state_dir) unlink는 missing_ok no-op, 분리 배선 정리용.
            await self._adapter.reset(workspace, conversation_id)
            if was_active:
                self._set_active(workspace, None)

    async def move_conversation(
        self, from_workspace: str, to_workspace: str, conversation_id: str
    ) -> dict:
        """대화를 다른 캔버스로 이동 — "대화가 작업을 따라간다".

        AI가 **새로 만든** 캔버스의 [열기]에서 호출된다(사용자 보고 2026-08-27:
        열기 순간 대화가 원 캔버스 키에 남아 "사라진 것처럼" 보였다). 대화
        디렉토리에는 SDK resume 포인터(agent_session.json)가 함께 있으므로
        이동만으로 **AI 컨텍스트도 이어진다** — resume은 session_id 기반이라
        캔버스 키와 무관하다(어댑터가 새 키 경로에서 같은 파일을 읽는다).

        같은 캔버스로의 이동은 active 지정만 한다(멱등). 이동은 대상 캔버스의
        active를 이 대화로 지정하고, 원 캔버스에서 active였다면 해제한다.
        """
        validate_workspace(from_workspace)
        validate_workspace(to_workspace)
        _validate_conversation_id(conversation_id)
        src = self._conv_dir(from_workspace, conversation_id)
        if not src.exists():
            raise ValueError(f"대화 {conversation_id!r}를 찾을 수 없다")
        if from_workspace == to_workspace:
            self._set_active(to_workspace, conversation_id)
            return self._conversation_meta(to_workspace, conversation_id)
        async with self._lock:  # 진행 중 턴과의 경합 차단 — 턴 완료 후 이동
            dst = self._conv_dir(to_workspace, conversation_id)
            if dst.exists():
                # id는 단조시각+랜덤이라 사실상 불가 — 그래도 덮어쓰기는 금지
                raise ValueError(
                    f"대상 캔버스에 같은 id의 대화가 이미 있다: {conversation_id!r}"
                )
            was_active = self.active_conversation(from_workspace) == conversation_id
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            if was_active:
                self._set_active(from_workspace, None)
            self._set_active(to_workspace, conversation_id)
        return self._conversation_meta(to_workspace, conversation_id)

    def list_conversations(self, workspace: str) -> dict:
        """대화 목록 (updated_at desc) + 활성 포인터."""
        validate_workspace(workspace)
        root = self._thread_dir(workspace) / "conversations"
        metas: list[dict] = []
        if root.exists():
            for d in root.iterdir():
                if d.is_dir() and NAME_PATTERN.fullmatch(d.name):
                    metas.append(self._conversation_meta(workspace, d.name))
        metas.sort(key=lambda m: (m["updated_at"] or "", m["id"]), reverse=True)
        return {"active": self.active_conversation(workspace), "conversations": metas}

    def _conversation_meta(self, workspace: str, conversation_id: str) -> dict:
        entries = self._read_log(workspace, conversation_id)
        title = next(
            (e["text"] for e in entries if e.get("role") == "user" and e.get("text")),
            None,
        )
        session_id: str | None = None
        try:
            session_raw = json.loads(
                (self._conv_dir(workspace, conversation_id) / "agent_session.json")
                .read_text(encoding="utf-8")
            )
            session_id = session_raw.get("session_id")
        except (FileNotFoundError, ValueError, OSError):
            pass  # 어댑터 소유 파일 — 없거나 분리 배선이면 표시 생략 (best-effort)
        return {
            "id": conversation_id,
            "title": (title[:_TITLE_MAX] if title else None),
            "created_at": entries[0]["at"] if entries else None,
            "updated_at": entries[-1]["at"] if entries else None,
            "message_count": len(entries),
            "session_id": session_id,
        }

    # ── 턴 ───────────────────────────────────────────────────────────────────

    async def send(
        self, text: str, context: dict[str, Any] | None = None
    ) -> AsyncIterator[ChatEvent]:
        workspace = (context or {}).get("workspace") or DRAFT
        requested = (context or {}).get("conversation")
        try:
            validate_workspace(workspace)
            if requested is not None:
                _validate_conversation_id(requested)
        except ValueError as e:
            yield ChatEvent(type="error", message=str(e))
            return
        # lock 명시적 획득 — aclose() 시 finally로 보장 해제
        await self._lock.acquire()
        try:
            # 대화 해석 — 명시 id는 실존 필수(오래된 클라 참조 방지), 생략은 active
            # 또는 자동 생성. 보낸 대화가 active로 승격 (사용자 의도 추종).
            if requested is not None:
                if not self._conv_dir(workspace, requested).exists():
                    yield ChatEvent(
                        type="error", message=f"대화 {requested!r}를 찾을 수 없다"
                    )
                    return
                conversation = requested
            else:
                conversation = self.active_conversation(workspace)
                if conversation is None:
                    conversation = self._new_conversation_id()
                    self._conv_dir(workspace, conversation).mkdir(
                        parents=True, exist_ok=True
                    )
            self._set_active(workspace, conversation)
            self._append(workspace, conversation, {"role": "user", "text": text})
            prompt = f"[현재 캔버스: {workspace}]\n{text}"
            collected_text: list[str] = []
            actions: list[dict] = []
            # 인증 실패는 error가 아니라 assistant_text로 흘러오는 경우가 있다
            # (SDK가 401 본문을 텍스트로 전달 — 라이브 실측 시퀀스:
            #  assistant_text("Failed to authenticate. API Error: 401 …")
            #  → error("에이전트 오류 (session=…)") → done).
            # 그 원문은 **노출도 영속도 하지 않고**(사용자가 읽을 답변이 아니다)
            # 분류 코드를 실은 error 하나로 대체한다 — 프론트의 복구 카드 트리거.
            auth_pending = False

            def auth_error(message: str) -> ChatEvent:
                """인증 실패 안내 이벤트 — 만드는 자리에서 기억도 남긴다.

                기억이 남아야 다음 진입에서 **메시지를 보내기 전에** 막을 수 있다
                (감사 우려 2 — 만료 토큰은 `auth status`로는 영영 안 잡힌다).
                """
                self._auth_memo.record()
                return ChatEvent(type="error", code=AUTH_ERROR_CODE, message=message)

            try:
                try:
                    # 어댑터 스트림 명시적 정리 — 외부 제너레이터만 닫히는 엣지
                    # (소비자 cancel이 첫 스텝 전 도달)에서도 GC에 안 매달린다
                    async with aclosing(
                        self._adapter.send(
                            prompt, workspace=workspace, conversation=conversation
                        )
                    ) as stream:
                        async for ev in stream:
                            if ev.type == "assistant_text" and ev.text:
                                if classify_auth_failure_text(ev.text):
                                    auth_pending = True
                                    continue  # 원문 폐기 — 로그에도 남기지 않는다
                                collected_text.append(ev.text)
                            if ev.type == "action" and ev.action:
                                actions.append(ev.action)
                            if ev.type == "error":
                                if classify_auth_failure(ev.message):
                                    # 이미 error가 났으면 코드만 얹는다 (중복 삽입 금지)
                                    self._auth_memo.record()
                                    ev = ev.model_copy(
                                        update={"code": AUTH_ERROR_CODE}
                                    )
                                    auth_pending = False
                                elif auth_pending:
                                    # 인증 실패의 후속 증상(예: "에이전트 오류
                                    # (session=…)") — 한 턴에 안내는 하나만 남긴다
                                    continue
                            if ev.type == "done" and auth_pending:
                                auth_pending = False
                                yield auth_error(_AUTH_ERROR_MESSAGE)
                            yield ev
                except Exception as e:  # noqa: BLE001 — 어댑터 장애를 채팅 에러로 변환
                    message = str(e)
                    if classify_auth_failure(message):
                        auth_pending = False
                        yield auth_error(message)
                    elif not auth_pending:
                        yield ChatEvent(type="error", message=message)
                # done 없이 끝난 스트림(어댑터 조기 종료·예외)에서도 안내를 잃지 않는다
                if auth_pending:
                    auth_pending = False
                    yield auth_error(_AUTH_ERROR_MESSAGE)
            finally:
                if collected_text or actions:
                    self._append(workspace, conversation,
                                 {"role": "assistant",
                                  "text": "\n".join(collected_text),
                                  "actions": actions})
        finally:
            self._lock.release()

    # ── 조회·초기화 ──────────────────────────────────────────────────────────

    def history(
        self, workspace: str, limit: int = 200, conversation_id: str | None = None
    ) -> list[dict]:
        validate_workspace(workspace)
        if conversation_id is not None:
            _validate_conversation_id(conversation_id)
        cid = conversation_id or self.active_conversation(workspace)
        if cid is None:
            return []
        return self._read_log(workspace, cid)[-limit:]

    async def reset(self, workspace: str) -> None:
        """활성 대화만 archive + 어댑터 세션 초기화. 진행 중 턴 완료 대기.

        (대화 다중화 후 의미: [새 대화]와 달리 현 대화를 목록에서도 치운다)
        """
        validate_workspace(workspace)
        async with self._lock:
            cid = self.active_conversation(workspace)
            if cid is None:
                return
            conv_dir = self._conv_dir(workspace, cid)
            archive = self._thread_dir(workspace) / "archive"
            archive.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            moved = True
            try:
                shutil.move(str(conv_dir), str(archive / f"{cid}-{ts}"))
            except OSError:
                moved = False  # 이동 실패 비치명 — 포인터만 해제해도 다음 send는 새 대화
            if moved:
                # move 성공 후에만 세션 정리 — 실패 시 대화가 목록에 남으므로
                # resume 컨텍스트를 보존한다 (재선택하면 이어짐, 리뷰 확정 수리)
                await self._adapter.reset(workspace, cid)
            self._set_active(workspace, None)

    def _read_log(self, workspace: str, conversation_id: str) -> list[dict]:
        path = self._log_path(workspace, conversation_id)
        if not path.exists():
            return []
        result = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # 손상 라인은 store.py _read 관용 패턴으로 skip
        return result

    def _append(self, workspace: str, conversation_id: str, entry: dict) -> None:
        d = self._conv_dir(workspace, conversation_id)
        d.mkdir(parents=True, exist_ok=True)
        # 단조 시각 — ``at``은 목록 정렬 키(updated_at desc)라 동률이면 어느 대화가
        # 더 최근인지 판정 불가 = 순서가 뒤집힌다 (id 충돌과 같은 뿌리, 이슈 10).
        entry = {"at": monotonic_now().isoformat(), **entry}
        with self._log_path(workspace, conversation_id).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
