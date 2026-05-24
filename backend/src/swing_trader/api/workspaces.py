"""워크스페이스 API — Claude–Canvas 협업 채널 (ADR 0007).

PUT/GET/LIST/DELETE 4 라우트 + 네임스페이스 prefix 화이트리스트 가드 + 이름 규약 검증.
정책 강제는 *UI 차원*(슬라이스 2 — `claude/*` read-only)이고, 백엔드는 *코드 차원
격리가 아닌 prefix 가드*만 둔다 (ADR 0007 결정 4번 — 1인용 신뢰 모델).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..dependencies import get_workspaces
from ..nodes import PipelineSpec
from ..workspaces import Workspace, WorkspaceMeta, WorkspaceStore

router = APIRouter()

# ADR 0007 결정 2번 — namespace 화이트리스트. 그 외 prefix는 422.
ALLOWED_NAMESPACES = frozenset({"user", "claude"})
# 이름 규약 — `[a-zA-Z0-9_-]+` (slash/dot/공백 금지 — path-traversal·디스크 안전).
NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")


def _validate_namespace(namespace: str) -> None:
    if namespace not in ALLOWED_NAMESPACES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid namespace {namespace!r}: must be one of "
                f"{sorted(ALLOWED_NAMESPACES)}"
            ),
        )


def _validate_name(name: str) -> None:
    if not NAME_PATTERN.fullmatch(name):
        raise HTTPException(
            status_code=422,
            detail=f"Invalid name {name!r}: must match [a-zA-Z0-9_-]+",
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
) -> Workspace:
    _validate_namespace(namespace)
    _validate_name(name)
    return store.put(
        namespace,
        name,
        spec=body.spec,
        label=body.label,
        description=body.description,
    )


@router.get("/workspaces", response_model=list[WorkspaceMeta])
def list_workspaces(
    prefix: str,
    store: WorkspaceStore = Depends(get_workspaces),
) -> list[WorkspaceMeta]:
    _validate_namespace(prefix)
    return store.list(prefix)


@router.get("/workspaces/{namespace}/{name}", response_model=Workspace)
def get_workspace(
    namespace: str,
    name: str,
    store: WorkspaceStore = Depends(get_workspaces),
) -> Workspace:
    _validate_namespace(namespace)
    _validate_name(name)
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
    _validate_namespace(namespace)
    _validate_name(name)
    if not store.delete(namespace, name):
        raise HTTPException(status_code=404, detail="Workspace not found")
    return Response(status_code=204)
