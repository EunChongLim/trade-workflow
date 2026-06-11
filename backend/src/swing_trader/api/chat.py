"""AI 패널 API — 채팅 WS(dual-pump cancel) + 히스토리/리셋/스냅샷 복원 (스펙 2026-06-12).

WS 프로토콜:
  클라 → 서버: {"text": str, "context": {"workspace": "<캔버스 키>"}}  (연결당 여러 턴)
  클라 → 서버: 턴 진행 중 {"type": "cancel"} — 즉시 중단 (어댑터 취소 배관 연결)
  서버 → 클라: ChatEvent JSON(+workspace echo) 연속 → done | error | cancelled
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..chat.wskey import DRAFT, validate_workspace
from ..dependencies import get_chat_manager, get_snapshots, get_workspaces
from .workspaces import validate_name, validate_namespace

logger = logging.getLogger(__name__)
router = APIRouter()


def _validated(workspace: str) -> str:
    try:
        validate_workspace(workspace)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return workspace


@router.get("/chat/history")
def chat_history(
    workspace: str = Query(default=DRAFT),
    manager=Depends(get_chat_manager),
) -> list[dict]:
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    return manager.history(_validated(workspace))


class ResetBody(BaseModel):
    workspace: str = DRAFT


@router.post("/chat/reset")
async def chat_reset(
    body: ResetBody | None = None,
    manager=Depends(get_chat_manager),
) -> dict:
    """해당 캔버스 스레드만 초기화. in-flight 턴 완료까지 블록(중단은 WS cancel)."""
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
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
    validate_namespace(body.namespace)
    validate_name(body.name)
    if snapshots is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    if not snapshots.restore(body.namespace, body.name, store):
        raise HTTPException(status_code=404, detail="복원할 스냅샷이 없습니다")
    return {"ok": True}


@router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    manager = getattr(websocket.app.state, "chat_manager", None)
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
            cancelled = await _pump_turn(websocket, manager, text, context, workspace)
            if cancelled:
                await websocket.send_json({"type": "cancelled", "workspace": workspace})
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("chat ws failed")
        try:
            await websocket.close()
        except RuntimeError:
            pass


async def _pump_turn(
    websocket: WebSocket, manager, text: str, context: dict, workspace: str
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
                    )
                    next_ev = asyncio.ensure_future(anext(agen_it))
        finally:
            for t in (next_ev, recv):
                if not t.done():
                    t.cancel()
            # cancel()된 태스크 예외 전파 차단
            await asyncio.gather(next_ev, recv, return_exceptions=True)
    return cancelled
