"""워크스페이스 API — Claude–Canvas 협업 채널 (ADR 0007).

PUT/GET/LIST/DELETE 4 라우트 + 네임스페이스 prefix 화이트리스트 가드 + 이름 규약 검증.
정책 강제는 *UI 차원*(슬라이스 2 — `claude/*` read-only)이고, 백엔드는 *코드 차원
격리가 아닌 prefix 가드*만 둔다 (ADR 0007 결정 4번 — 1인용 신뢰 모델).
"""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..dependencies import get_snapshots, get_workspaces, user_stores_of
from ..nodes import PipelineSpec, format_timeframe_violations, timeframe_violations
from ..workspaces import (
    ALLOWED_NAMESPACES,
    RESERVED_NAMES,
    Workspace,
    WorkspaceBroker,
    WorkspaceMeta,
    WorkspaceStore,
    is_reserved_name,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# ADR 0007 결정 2번 — namespace 화이트리스트. 그 외 prefix는 422. (단일 원천: workspaces/store.py)
# 이름 규약 — `[a-zA-Z0-9_-]+` (slash/dot/공백 금지 — path-traversal·디스크 안전).
NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")


def validate_namespace(namespace: str) -> None:
    if namespace not in ALLOWED_NAMESPACES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid namespace {namespace!r}: must be one of "
                f"{sorted(ALLOWED_NAMESPACES)}"
            ),
        )


def validate_name(name: str) -> None:
    if not NAME_PATTERN.fullmatch(name):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid name {name!r}: must match [a-zA-Z0-9_-]+",
        )
    # 이름은 곧 파일명(`{name}.json`)이다. Windows에서 `CON`·`NUL`·`COM1` 등은
    # 확장자를 붙여도 *장치*로 해석돼 열기가 500이 아니라 **행(hang)** 으로 끝난다
    # (`CON.json.tmp` open → WinError 233). 500도 못 보는 자리라 여기서 막는다.
    if is_reserved_name(name):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid name {name!r}: Windows 예약 장치명은 쓸 수 없습니다 "
                f"({', '.join(sorted(RESERVED_NAMES))})"
            ),
        )


class WorkspaceUpsert(BaseModel):
    spec: PipelineSpec
    label: str | None = None
    description: str | None = None


@router.put("/workspaces/{namespace}/{name}", response_model=Workspace)
def put_workspace(
    namespace: str,
    name: str,
    body: WorkspaceUpsert,
    store: WorkspaceStore = Depends(get_workspaces),
    snapshots=Depends(get_snapshots),
) -> Workspace:
    validate_namespace(namespace)
    validate_name(name)
    # timeframe 정직 가드 (ADR 0013) — 엔진이 못 돌리는 봉 단위의 스펙을
    # 조용히 저장하면 "일봉으로 실행되는 초단타"라는 오해가 영속된다. 그래프
    # 전체 검증(Pipeline)은 작업 중 관용을 위해 여기서 안 하지만, timeframe은
    # 스펙 단위 속성이라 저장 시점에 판정 가능하고 지금 막는 것이 정직하다.
    violations = timeframe_violations(body.spec)
    if violations:
        raise HTTPException(
            status_code=400, detail=format_timeframe_violations(violations)
        )
    # 비파괴 덮어쓰기 — 기존 워크스페이스가 있으면 put 직전 스냅샷 백업.
    # AI 쓰기(chat tools)와 동일한 복구 경로(restore=단계별 undo)를 사용자
    # 저장에도 부여한다. 신규 생성은 save() 호출자 계약대로 백업 제외.
    if snapshots is not None:
        existing = store.get(namespace, name)
        if existing is not None:
            snapshots.save(existing)
    return store.put(
        namespace,
        name,
        spec=body.spec,
        label=body.label,
        description=body.description,
    )


# ── draft 서버 미러 (.scratch/ai-panel-conversations/02) ─────────────────────
# 프론트가 draft 캔버스 편집을 디바운스 push — AI 패널 도구가 draft를 읽고
# 수정하는 통로. 스키마 검증만(작업 중 그래프 관용 — Pipeline() 그래프 검증
# 없음), 스냅샷 없음(자동저장이 회전을 오염시키지 않게 — AI 쓰기만 스냅샷).


class DraftUpsert(BaseModel):
    spec: PipelineSpec


@router.get("/draft", response_model=Workspace)
def get_draft(store: WorkspaceStore = Depends(get_workspaces)) -> Workspace:
    ws = store.get("draft", "draft")
    if ws is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    return ws


@router.put("/draft", response_model=Workspace)
def put_draft(
    body: DraftUpsert,
    store: WorkspaceStore = Depends(get_workspaces),
) -> Workspace:
    return store.put("draft", "draft", spec=body.spec)


@router.get("/workspaces", response_model=list[WorkspaceMeta])
def list_workspaces(
    prefix: str,
    store: WorkspaceStore = Depends(get_workspaces),
) -> list[WorkspaceMeta]:
    validate_namespace(prefix)
    return store.list(prefix)


@router.get("/workspaces/{namespace}/{name}", response_model=Workspace)
def get_workspace(
    namespace: str,
    name: str,
    store: WorkspaceStore = Depends(get_workspaces),
) -> Workspace:
    validate_namespace(namespace)
    validate_name(name)
    ws = store.get(namespace, name)
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


@router.delete("/workspaces/{namespace}/{name}", status_code=204)
def delete_workspace(
    namespace: str,
    name: str,
    store: WorkspaceStore = Depends(get_workspaces),
) -> Response:
    validate_namespace(namespace)
    validate_name(name)
    if not store.delete(namespace, name):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return Response(status_code=204)


@router.websocket("/ws/workspaces")
async def workspaces_ws(websocket: WebSocket) -> None:
    """Workspace upsert/delete 이벤트 push 채널 (ADR 0007 결정 5번).

    프로토콜:
      클라 연결 시 ``?prefix={namespace}`` 쿼리 — namespace 화이트리스트 검증.
      서버 → 클라: ``{type: "workspace_upserted" | "workspace_deleted",
                       namespace, name, updated_at}`` JSON.
      클라 끊김 또는 서버 종료 시 unsubscribe.
    """
    prefix = websocket.query_params.get("prefix")
    if prefix not in ALLOWED_NAMESPACES:
        await websocket.close(code=1008, reason="invalid namespace prefix")
        return

    # 이슈 14 A항 — broker가 사용자별이라 구독자는 **자기 워크스페이스 이벤트만**
    # 받는다. 이전에는 모든 접속자가 모든 upsert를 받았다(감사 §1.3).
    stores = user_stores_of(websocket)
    if stores is None:  # pragma: no cover - 게이트가 먼저 끊는다
        await websocket.close(code=1008, reason="unauthenticated")
        return
    broker: WorkspaceBroker = stores.broker
    await websocket.accept()
    queue = broker.subscribe(prefix)

    async def drain_events() -> None:
        try:
            while True:
                event = await queue.get()
                await websocket.send_json(event.to_dict())
        except WebSocketDisconnect:
            return
        except Exception:
            logger.exception("workspace ws drain failed")

    async def detect_disconnect() -> None:
        try:
            while True:
                # 클라가 보내는 메시지는 없지만 수신 시도로 disconnect 감지
                await websocket.receive_text()
        except WebSocketDisconnect:
            return

    drain_task = asyncio.create_task(drain_events())
    disconnect_task = asyncio.create_task(detect_disconnect())
    try:
        await asyncio.wait(
            {drain_task, disconnect_task}, return_when=asyncio.FIRST_COMPLETED
        )
    finally:
        broker.unsubscribe(queue)
        drain_task.cancel()
        disconnect_task.cancel()
        try:
            await websocket.close()
        except RuntimeError:
            pass
