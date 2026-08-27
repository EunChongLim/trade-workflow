"""배경 백테스트 실행 상태 REST — /runs/active (턴-생존 백테스트, Task C1).

``run_backtest``가 턴 안에서 동기 블로킹하는 대신 배경 스레드로 넘어가
즉시 반환하도록 바뀌면서(chat/background_runs.py), 채팅 ⏹는 더 이상 "지금
도는 계산"에 닿지 못한다 — asyncio 태스크 취소는 SDK 왕복만 끊을 뿐 별도
스레드에서 도는 동기 실행은 못 끊는다. 그래서 취소는 이 REST 엔드포인트가
**유일한 경로**다: 프론트가 여기로 진행을 보여주고, 잘못 돌린 25분짜리
실행을 끊는다.

인증·사용자 격리는 ``get_active_runs``(→ ``get_user_stores`` → 로그인 필요)가
한다 — ``/run-history``와 같은 관례(라우터 레벨 ``Depends(get_current_user)``를
따로 얹지 않고, 스토어 해석 의존성 안에 이미 박혀 있다).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_active_runs

router = APIRouter()

# 아무 것도 돈 적이 없을 때의 고정 shape — GET이 매번 같은 키 집합을 돌려줘야
# 프론트가 "이 필드가 있다/없다"를 매번 분기하지 않고 status만 보면 된다.
# job_id — 이 배경 작업 자체의 식별자다. run_history의 **진짜** run_id가
# 아니다(그건 완료 후 result.run_id에서만 나온다) — 리뷰에서 이름이 같아
# GET /run-history/{job_id}가 404 나는 사고가 났던 자리라 여기서도 명시한다.
_EMPTY: dict[str, Any] = {
    "job_id": None,
    "workspace": None,
    "status": None,
    "started_at": None,
    "finished_at": None,
    "progress": None,
    "error": None,
    "result": None,
    "acknowledged": None,
}


@router.get("/runs/active")
def get_active_run(registry=Depends(get_active_runs)) -> dict[str, Any]:
    """진행 중인 런이 있으면 그 진행 상황, 없으면 마지막으로 끝난 런의 종료
    상태(status: done/error/cancelled), 아무 것도 돈 적이 없으면 status=None인
    고정 shape. 항상 200 — "아직 없음"도 정상 상태라 404로 취급하지 않는다.
    """
    return registry.snapshot() or dict(_EMPTY)


@router.post("/runs/active/cancel")
def cancel_active_run(registry=Depends(get_active_runs)) -> dict:
    """실행 중인 런에 취소 신호. 취소할 대상이 없으면 404 — 이미 끝났거나
    애초에 아무 것도 안 돌고 있었다는 뜻이다.
    """
    if not registry.cancel():
        raise HTTPException(status_code=404, detail="취소할 실행 중인 백테스트가 없다")
    return {"ok": True}


@router.post("/runs/active/dismiss")
def dismiss_active_run(registry=Depends(get_active_runs)) -> dict:
    """종료된 런의 상태 바를 "확인함"으로 접는다(연구실 ✕ 닫기). 슬롯은
    비우지 않는다 — AI의 read_run_status가 읽을 사실(에러 텍스트·결과)은
    남고, 화면만 접힌다. 확인할 종료 상태가 없으면(실행 중이거나 돈 적
    없음) 404 — cancel의 404 관례와 동형.
    """
    if not registry.acknowledge():
        raise HTTPException(status_code=404, detail="지울 종료된 백테스트 상태가 없다")
    return {"ok": True}
