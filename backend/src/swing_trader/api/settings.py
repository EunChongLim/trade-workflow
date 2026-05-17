"""설정 API — 동시 in-flight KIS 캡(K) 조회/변경 (ADR 0004 "추가").

GET: 현재 K. PUT: 검증(StrictInt≥1) → 저장소 영속 → 공유 KisClient에
라이브 적용(set_limit). 잘못된 값은 422(저장·적용 모두 일어나지 않음).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StrictInt

from ..dependencies import get_kis_client, get_settings
from ..settings import DEFAULT_MAX_INFLIGHT, SettingsStore

router = APIRouter()

_KEY = "max_inflight"


class SettingsState(BaseModel):
    max_inflight: int


class SettingsPatch(BaseModel):
    # StrictInt — bool/float/str 거부. ge=1 — ≤0 거부. (ADR: 명시적 거부)
    max_inflight: StrictInt = Field(ge=1)


@router.get("/settings", response_model=SettingsState)
def get_settings_state(
    store: SettingsStore = Depends(get_settings),
) -> SettingsState:
    return SettingsState(
        max_inflight=store.get(_KEY, DEFAULT_MAX_INFLIGHT)
    )


@router.put("/settings", response_model=SettingsState)
def put_settings_state(
    patch: SettingsPatch,
    store: SettingsStore = Depends(get_settings),
    kis_client=Depends(get_kis_client),
) -> SettingsState:
    store.set(_KEY, patch.max_inflight)
    kis_client.set_limit(patch.max_inflight)
    return SettingsState(max_inflight=patch.max_inflight)
