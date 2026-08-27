"""AI 패널 API — 채팅 WS(dual-pump cancel) + 대화 목록/히스토리/리셋/스냅샷 복원.

WS 프로토콜 (스펙 2026-06-12 + 대화 다중화 .scratch/ai-panel-conversations/01):
  클라 → 서버: {"text": str, "context": {"workspace": "<캔버스 키>",
               "conversation": "<대화 id>"?}}  (연결당 여러 턴)
  클라 → 서버: 턴 진행 중 {"type": "cancel"} — 즉시 중단 (어댑터 취소 배관 연결)
  서버 → 클라: ChatEvent JSON(+workspace/conversation echo) 연속 → done | error | cancelled
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..chat.wskey import DRAFT, NAME_PATTERN, validate_workspace
from ..dependencies import (
    get_chat_manager,
    get_claude_auth,
    get_snapshots,
    get_workspaces,
    require_owner,
    user_stores_of,
)
from .workspaces import validate_name, validate_namespace

logger = logging.getLogger(__name__)
router = APIRouter()

# 이슈 13이 게이트(`OWNER_ONLY_ROUTES`)에만 걸어 둔 세 경로의 짝 — 당시 이 파일이
# 다른 작업에 점유돼 라우터 레벨 방어선을 못 붙였다(이슈 15 B항).
# 대상은 **프로세스 전역 Claude 자격**을 건드리는 것들이다: 서버 데스크톱에 콘솔
# 창을 띄우거나(open-login), `oauth_token.json`과 `os.environ`을 갈아치우는
# (token PUT/DELETE) 동작 — 멤버 한 명이 전원의 AI 패널을 죽일 수 있는 자리다.
# 조회(status)·검증(verify)은 자기 세션 안의 읽기라 그대로 둔다.
owner_router = APIRouter(dependencies=[Depends(require_owner)])


def _validated(workspace: str) -> str:
    try:
        validate_workspace(workspace)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return workspace


def _validated_conversation(conversation_id: str) -> str:
    if not NAME_PATTERN.fullmatch(conversation_id):
        raise HTTPException(
            status_code=422,
            detail=f"대화 id {conversation_id!r}는 [a-zA-Z0-9_-]+ 형식이어야 한다",
        )
    return conversation_id


def _manager_or_503(manager):
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    return manager


@router.get("/chat/history")
def chat_history(
    workspace: str = Query(default=DRAFT),
    conversation_id: str | None = Query(default=None),
    manager=Depends(get_chat_manager),
) -> list[dict]:
    manager = _manager_or_503(manager)
    if conversation_id is not None:
        _validated_conversation(conversation_id)
    return manager.history(_validated(workspace), conversation_id=conversation_id)


# ── 대화 목록/생성/선택/삭제 ──────────────────────────────────────────────────

@router.get("/chat/conversations")
def list_conversations(
    workspace: str = Query(default=DRAFT),
    manager=Depends(get_chat_manager),
) -> dict:
    manager = _manager_or_503(manager)
    return manager.list_conversations(_validated(workspace))


class ConversationCreateBody(BaseModel):
    workspace: str = DRAFT


@router.post("/chat/conversations")
def create_conversation(
    body: ConversationCreateBody | None = None,
    manager=Depends(get_chat_manager),
) -> dict:
    """[새 대화] — 새 대화를 만들고 active로 지정한다 (이전 대화는 목록에 남음)."""
    manager = _manager_or_503(manager)
    workspace = _validated((body or ConversationCreateBody()).workspace)
    return manager.create_conversation(workspace)


class ConversationSelectBody(BaseModel):
    workspace: str = DRAFT
    conversation_id: str


@router.post("/chat/conversations/select")
def select_conversation(
    body: ConversationSelectBody,
    manager=Depends(get_chat_manager),
) -> dict:
    """이전 대화 선택 — 다음 send가 그 대화의 세션ID로 resume된다."""
    manager = _manager_or_503(manager)
    workspace = _validated(body.workspace)
    cid = _validated_conversation(body.conversation_id)
    try:
        return manager.select_conversation(workspace, cid)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


class ConversationMoveBody(BaseModel):
    from_workspace: str
    to_workspace: str
    conversation_id: str


@router.post("/chat/conversations/move")
async def move_conversation(
    body: ConversationMoveBody,
    manager=Depends(get_chat_manager),
) -> dict:
    """대화 동반 이동 — AI가 새로 만든 캔버스의 [열기]가 현재 대화를 함께 옮긴다.

    이동만으로 SDK resume 세션까지 이어진다(세션 파일이 대화 디렉토리 안 —
    session.py move_conversation 참조).
    """
    manager = _manager_or_503(manager)
    fw = _validated(body.from_workspace)
    tw = _validated(body.to_workspace)
    cid = _validated_conversation(body.conversation_id)
    try:
        return await manager.move_conversation(fw, tw, cid)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except OSError as e:
        # Windows 파일 잠금 등 — 상태 불변, 재시도 안내 (delete와 동일 관례)
        raise HTTPException(
            status_code=409,
            detail=f"대화 파일이 사용 중이라 이동하지 못했다 — 잠시 후 다시 시도: {e}",
        ) from e


@router.delete("/chat/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    workspace: str = Query(default=DRAFT),
    manager=Depends(get_chat_manager),
) -> dict:
    manager = _manager_or_503(manager)
    ws = _validated(workspace)
    cid = _validated_conversation(conversation_id)
    try:
        await manager.delete_conversation(ws, cid)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except OSError as e:
        # Windows 파일 잠금(백신/인덱서 등) — 상태 불변, 재시도 안내 (리뷰 확정 수리)
        raise HTTPException(
            status_code=409,
            detail=f"대화 파일이 사용 중이라 삭제하지 못했다 — 잠시 후 다시 시도: {e}",
        ) from e
    return {"ok": True}


class ResetBody(BaseModel):
    workspace: str = DRAFT


@router.post("/chat/reset")
async def chat_reset(
    body: ResetBody | None = None,
    manager=Depends(get_chat_manager),
) -> dict:
    """활성 대화만 초기화(아카이브). in-flight 턴 완료까지 블록(중단은 WS cancel)."""
    manager = _manager_or_503(manager)
    workspace = _validated((body or ResetBody()).workspace)
    await manager.reset(workspace)
    return {"ok": True}


class RestoreBody(BaseModel):
    namespace: str
    name: str


@router.post("/chat/restore-snapshot")
def restore_snapshot(
    body: RestoreBody,
    snapshots=Depends(get_snapshots),
    store=Depends(get_workspaces),
) -> dict:
    # draft 미러는 ("draft","draft") 단일 슬롯 — AI draft 수정 되돌리기 (이슈 02)
    if body.namespace == DRAFT:
        if body.name != DRAFT:
            raise HTTPException(
                status_code=422, detail="draft 캔버스는 name='draft' 단일 슬롯이다"
            )
    else:
        validate_namespace(body.namespace)
        validate_name(body.name)
    if snapshots is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    if not snapshots.restore(body.namespace, body.name, store):
        raise HTTPException(status_code=404, detail="복원할 스냅샷이 없습니다")
    return {"ok": True}


# ── Claude 연결 (.scratch/ai-panel-conversations/04) ─────────────────────────
# 상태 확인은 CLI 1회 스폰 — 서버 루프의 asyncio 서브프로세스 제약(이슈 03)을
# 피해 sync def(threadpool) + subprocess.run 경로를 쓴다.


def _auth_or_503(auth):
    if auth is None:
        raise HTTPException(status_code=503, detail="Claude 연결 미구성")
    return auth


@router.get("/chat/claude-auth/status")
def claude_auth_status(auth=Depends(get_claude_auth)) -> dict:
    """싼 조회 — `claude auth status --json`. 즉시 응답, 토큰·시간 미소모."""
    return _auth_or_503(auth).status()


@router.post("/chat/claude-auth/verify")
def claude_auth_verify(auth=Depends(get_claude_auth)) -> dict:
    """비싼 검증 — `claude -p` 1회. 액세스 토큰이 실제로 살아 있는지 확인한다.

    POST인 이유: 실제 모델 호출(토큰 소비)을 일으키는 부작용 있는 동작이라
    캐시·프리페치 대상이 되면 안 된다 (이슈 12 A — 상태 조회와 분리).
    """
    return _auth_or_503(auth).verify()


class TokenBody(BaseModel):
    token: str


@owner_router.post("/chat/claude-auth/token")
def claude_auth_save_token(body: TokenBody, auth=Depends(get_claude_auth)) -> dict:
    auth = _auth_or_503(auth)
    try:
        auth.save_token(body.token)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return auth.status()  # 저장 직후 연결 판정 동반 — UI가 즉시 결과 표시


@owner_router.delete("/chat/claude-auth/token")
def claude_auth_clear_token(auth=Depends(get_claude_auth)) -> dict:
    _auth_or_503(auth).clear_token()
    return {"ok": True}


class OpenLoginBody(BaseModel):
    mode: str = "login"


@owner_router.post("/chat/claude-auth/open-login")
def claude_auth_open_login(body: OpenLoginBody, auth=Depends(get_claude_auth)) -> dict:
    try:
        _auth_or_503(auth).open_login_window(body.mode)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:  # 비Windows 등 — 명확한 안내
        raise HTTPException(status_code=501, detail=str(e)) from e
    return {"ok": True}


@router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    # 이슈 14 A항 — 대화 스레드·SDK resume 세션·턴 락이 전부 사용자별 매니저에
    # 들어 있다. HTTP 라우트와 같은 레지스트리를 타므로 같은 인스턴스다.
    stores = user_stores_of(websocket)
    manager = stores.chat_manager if stores is not None else None
    if manager is None:
        await websocket.close(code=1013)  # Try Again Later
        return
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive_json()
            if not isinstance(incoming, dict) or incoming.get("type") == "cancel":
                continue  # 턴 밖 cancel·이물 무시
            text = (incoming.get("text") or "").strip()
            if not text:
                continue
            context = incoming.get("context") or {}
            workspace = context.get("workspace") or DRAFT
            conversation = context.get("conversation")
            cancelled = await _pump_turn(
                websocket, manager, text, context, workspace, conversation
            )
            if cancelled:
                await websocket.send_json(
                    {"type": "cancelled", "workspace": workspace}
                    | ({"conversation": conversation} if conversation else {})
                )
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("chat ws failed")
        try:
            await websocket.close()
        except RuntimeError:
            pass


async def _pump_turn(
    websocket: WebSocket,
    manager,
    text: str,
    context: dict,
    workspace: str,
    conversation: str | None = None,
) -> bool:
    """한 턴 dual-pump — 이벤트 송신과 cancel 수신을 동시 진행.

    반환: 사용자가 cancel로 중단했으면 True. aclosing이 제너레이터를 닫으면
    세션 finally(부분 로그 저장·lock 해제)→어댑터 produce 취소→SDK 정리로 이어진다
    (기존 취소 배관 — agent.py send finally). next_ev 태스크 cancel 경로도 같은
    finally들을 CancelledError로 통과한다.

    recv가 WebSocketDisconnect를 raise하면: finally(태스크 정리) → aclosing
    (제너레이터 정리·lock 해제) → 상위 chat_ws의 except WebSocketDisconnect로 전파.
    """
    cancelled = False
    async with aclosing(manager.send(text, context=context)) as agen:
        agen_it = agen.__aiter__()
        next_ev = asyncio.ensure_future(anext(agen_it))
        recv = asyncio.ensure_future(websocket.receive_json())
        try:
            while True:
                done, _ = await asyncio.wait(
                    {next_ev, recv}, return_when=asyncio.FIRST_COMPLETED
                )
                if recv in done:
                    msg = recv.result()  # WebSocketDisconnect는 상위로 전파
                    if isinstance(msg, dict) and msg.get("type") == "cancel":
                        cancelled = True
                        break
                    # 턴 막바지 레이스로 recv가 "다음 턴" 메시지를 선취할 수 있으나
                    # 버린다 — 프론트가 턴 중 입력을 busy로 막아 실경로 없음 (1인 도구 결정).
                    recv = asyncio.ensure_future(websocket.receive_json())
                if next_ev in done:
                    try:
                        ev = next_ev.result()
                    except StopAsyncIteration:
                        break
                    await websocket.send_json(
                        {**ev.model_dump(exclude_none=True), "workspace": workspace}
                        | ({"conversation": conversation} if conversation else {})
                    )
                    next_ev = asyncio.ensure_future(anext(agen_it))
        finally:
            for t in (next_ev, recv):
                if not t.done():
                    t.cancel()
            # cancel()된 태스크 예외 전파 차단
            await asyncio.gather(next_ev, recv, return_exceptions=True)
    return cancelled


router.include_router(owner_router)
