"""노드 빌드 REST — 승인·거절·상태 + 백엔드 재시작 (ADR 0015, 스펙 §3.4).

전부 **소유자 전용**이다: 빌드는 저장소(master)에 코드를 머지하고, 재시작은
프로세스 전체를 갈아치운다 — 멤버에게 열 수 있는 동작이 하나도 없다.
게이트(OWNER_ONLY_PATH_PREFIXES)가 바깥 겹, 라우터 레벨 require_owner가
안쪽 겹(autotrade와 같은 2겹 관례).

approve가 잡을 실제로 기동한다 — 채팅 도구 request_node_build는 승인 대기
슬롯을 만들 뿐이다(주인공 원칙). 잡 조립(빌더·게이트·백로그 콜백)은
``app.state.node_build_starter``로 주입된다: main.py가 실물을 배선하고,
테스트는 fake를 꽂는다.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from ..dependencies import require_owner

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_owner)])

# 아무 빌드도 없을 때의 고정 shape — active_runs._EMPTY와 같은 이유(프론트가
# status만 보면 되게).
_EMPTY: dict[str, Any] = {
    "build_id": None,
    "title": None,
    "requirement_md": None,
    "status": None,
    "stage": None,
    "error": None,
    "commit": None,
    "issue_path": None,
    "requested_at": None,
    "finished_at": None,
}


def _registry_or_503(request: Request):
    registry = getattr(request.app.state, "node_builds", None)
    if registry is None:
        raise HTTPException(status_code=503, detail="노드 빌드가 배선되지 않았습니다")
    return registry


@router.get("/node-builds/active")
def get_active_build(request: Request) -> dict[str, Any]:
    """현재 슬롯의 빌드(승인 대기/진행/최종) — 없으면 status=None 고정 shape."""
    registry = _registry_or_503(request)
    return registry.snapshot() or dict(_EMPTY)


@router.post("/node-builds/{build_id}/approve")
def approve_build(build_id: str, request: Request) -> dict[str, Any]:
    """승인 카드 [승인] — 여기서 빌드 잡이 실제로 시작된다."""
    registry = _registry_or_503(request)
    starter = getattr(request.app.state, "node_build_starter", None)
    if starter is None:
        raise HTTPException(status_code=503, detail="빌드 실행기가 배선되지 않았습니다")
    try:
        approved = registry.approve(build_id)
    except ValueError as e:
        status = 404 if "찾을 수 없다" in str(e) else 409
        raise HTTPException(status_code=status, detail=str(e)) from e
    starter(build_id)
    return approved


@router.post("/node-builds/{build_id}/reject")
def reject_build(build_id: str, request: Request) -> dict[str, Any]:
    registry = _registry_or_503(request)
    try:
        return registry.reject(build_id)
    except ValueError as e:
        status = 404 if "찾을 수 없다" in str(e) else 409
        raise HTTPException(status_code=status, detail=str(e)) from e


# ── 재시작 (스펙 §3.4) ───────────────────────────────────────────────────────
# 노드 레지스트리는 import 시점 등록이라 새 노드는 재시작해야 카탈로그에 뜬다.

_RESTART_DELAY_SEC = 0.5  # 응답이 클라이언트에 도착할 시간


def _default_restarter() -> None:  # pragma: no cover — 실프로세스 교체라 테스트 불가
    logger.info("백엔드 재시작 — os.execv(%s)", sys.argv)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def _auto_reload_active() -> bool:
    """uvicorn --reload로 떠 있으면 머지만으로 코드가 이미 재로딩된다."""
    return "--reload" in sys.argv


@router.post("/system/restart")
def restart_backend(request: Request) -> dict[str, Any]:
    """[적용(재시작)] — 응답을 보낸 뒤 프로세스를 self-exec로 교체한다.

    execv 실패(플랫폼 제약 등)는 프로세스가 그대로 살아 있으므로 프론트가
    /health 폴링 타임아웃으로 감지해 "수동 재시작" 안내로 폴백한다.
    """
    restarter = getattr(request.app.state, "restarter", None) or _default_restarter
    timer = threading.Timer(_RESTART_DELAY_SEC, restarter)
    timer.daemon = True
    timer.start()
    return {"ok": True, "auto_reload": _auto_reload_active()}
