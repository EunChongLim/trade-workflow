"""설정 API — 동시 in-flight KIS 캡(K) + AI 패널 모델 조회/변경 (ADR 0004 "추가").

GET: 현재 설정. PUT: 검증 → 저장소 영속 → (max_inflight만) 공유 KisClient에
라이브 적용. 잘못된 값은 422(저장·적용 모두 일어나지 않음).

chat_model 변경은 다음 백엔드 재시작 시 반영된다 — 어댑터가 기동 시 모델을 고정
주입받으므로(1인 도구 YAGNI, 라이브 반영 불필요).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StrictInt, field_validator

from ..dependencies import get_kis_client, get_settings
from ..settings import DEFAULT_MAX_INFLIGHT, DEFAULT_CHAT_MODEL, SettingsStore

router = APIRouter()

_KEY_INFLIGHT = "max_inflight"
_KEY_CHAT_MODEL = "chat_model"


class SettingsState(BaseModel):
    max_inflight: int
    # 현재 저장된 chat_model (기본값은 DEFAULT_CHAT_MODEL)
    chat_model: str


class SettingsPatch(BaseModel):
    # StrictInt — bool/float/str 거부. ge=1 — ≤0 거부. (ADR: 명시적 거부)
    max_inflight: StrictInt = Field(default=None, ge=1)  # type: ignore[assignment]
    # None=미변경, 빈 문자열 거부
    chat_model: str | None = None

    @field_validator("chat_model")
    @classmethod
    def _no_empty_model(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("chat_model은 빈 문자열이 허용되지 않는다")
        return v


@router.get("/settings", response_model=SettingsState)
def get_settings_state(
    store: SettingsStore = Depends(get_settings),
) -> SettingsState:
    return SettingsState(
        max_inflight=store.get(_KEY_INFLIGHT, DEFAULT_MAX_INFLIGHT),
        chat_model=store.get(_KEY_CHAT_MODEL, DEFAULT_CHAT_MODEL),
    )


@router.put("/settings", response_model=SettingsState)
def put_settings_state(
    patch: SettingsPatch,
    store: SettingsStore = Depends(get_settings),
    kis_client=Depends(get_kis_client),
) -> SettingsState:
    if patch.max_inflight is not None:
        store.set(_KEY_INFLIGHT, patch.max_inflight)
        kis_client.set_limit(patch.max_inflight)
    if patch.chat_model is not None:
        # chat_model 변경은 저장만 — 라이브 반영은 다음 재시작 시 (YAGNI)
        store.set(_KEY_CHAT_MODEL, patch.chat_model)
    return SettingsState(
        max_inflight=store.get(_KEY_INFLIGHT, DEFAULT_MAX_INFLIGHT),
        chat_model=store.get(_KEY_CHAT_MODEL, DEFAULT_CHAT_MODEL),
    )
