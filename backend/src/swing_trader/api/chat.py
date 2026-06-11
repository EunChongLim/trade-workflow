"""AI 패널 API — 채팅 WS + 히스토리/리셋/스냅샷 복원 (ADR 0010).

WS 프로토콜 (ws/pipeline/run과 동형):
  클라 → 서버: {"text": str, "context": {"workspace": "ns/name"}?}  (연결당 여러 턴)
  서버 → 클라: ChatEvent JSON 연속 — assistant_text* / action* → done | error
"""

from __future__ import annotations

import logging
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..dependencies import get_chat_manager, get_snapshots, get_workspaces
from .workspaces import validate_name, validate_namespace

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/chat/history")
def chat_history(manager=Depends(get_chat_manager)) -> list[dict]:
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    return manager.history("draft")  # Task 8에서 workspace 파라미터화


@router.post("/chat/reset")
async def chat_reset(manager=Depends(get_chat_manager)) -> dict:
    """in-flight 턴 완료까지 블록 — 취소 탈출구는 어댑터 타임아웃(Task 10)이 담당."""
    if manager is None:
        raise HTTPException(status_code=503, detail="AI 패널 미구성(어댑터 미배선)")
    await manager.reset("draft")  # Task 8에서 workspace 파라미터화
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
        await websocket.close(code=1013)  # 1013 = Try Again Later
        return
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive_json()
            text = (incoming.get("text") or "").strip()
            if not text:
                continue
            async with aclosing(manager.send(text, context=incoming.get("context"))) as agen:
                async for ev in agen:
                    await websocket.send_json(ev.model_dump(exclude_none=True))
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("chat ws failed")
        try:
            await websocket.close()
        except RuntimeError:
            pass
