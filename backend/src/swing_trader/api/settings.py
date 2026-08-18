"""설정 API — 전역 인프라 정책과 개인 취향을 **다른 저장소로** 가른다 (이슈 14 C항).

| 키 | 어디에 | 왜 |
|---|---|---|
| `max_inflight` | 전역(`.cache/settings.json`) · **소유자만 변경** | KIS 동시 in-flight 캡은 공유 KisClient 하나에 걸리는 공유 자원 정책이다. 멤버가 바꾸면 남의 실행 속도·레이트 한도에 영향을 준다 (ADR 0004 "추가") |
| `chat_model` | 개인(`.cache/users/<id>/settings.json`) | 자기 대화에만 적용. 비용도 소유자 구독 공유라 정책 차이가 없다 |
| `chat_turn_timeout_sec` | 개인 | 턴 락이 사용자별이라(이슈 14 A항) 남의 턴을 늘리지 않는다 |

GET: 현재 설정 + `max_inflight_editable`(소유자 여부 — UI가 잠금 표시에 쓴다).
PUT: 검증 → 저장소 영속 → (max_inflight만) 공유 KisClient에 라이브 적용.
잘못된 값은 422, 멤버의 `max_inflight` 변경 시도는 403(저장·적용 모두 없음).

chat_model·chat_turn_timeout_sec은 다음 턴부터 반영(어댑터가 매 턴 재조회).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt, field_validator

from ..dependencies import (
    get_current_user,
    get_kis_client,
    get_settings,
    get_user_settings,
)
from ..settings import DEFAULT_MAX_INFLIGHT, DEFAULT_CHAT_MODEL, DEFAULT_CHAT_TURN_TIMEOUT_SEC, SettingsStore

router = APIRouter()

_KEY_INFLIGHT = "max_inflight"
_KEY_CHAT_MODEL = "chat_model"
_KEY_TURN_TIMEOUT = "chat_turn_timeout_sec"


class SettingsState(BaseModel):
    max_inflight: int
    # 현재 저장된 chat_model (기본값은 DEFAULT_CHAT_MODEL)
    chat_model: str
    # 현재 저장된 chat_turn_timeout_sec (기본값은 DEFAULT_CHAT_TURN_TIMEOUT_SEC)
    chat_turn_timeout_sec: int
    # 이 사용자가 공유 자원 정책을 바꿀 수 있는가 (= 소유자인가).
    max_inflight_editable: bool = True


class SettingsPatch(BaseModel):
    # StrictInt — bool/float/str 거부. ge=1 — ≤0 거부. (ADR: 명시적 거부)
    max_inflight: StrictInt = Field(default=None, ge=1)  # type: ignore[assignment]
    # None=미변경, 빈 문자열 거부
    chat_model: str | None = None
    # 30초 미만은 정상 턴도 끊는다 — 하한 30, 상한 1시간
    chat_turn_timeout_sec: StrictInt = Field(default=None, ge=30, le=3600)  # type: ignore[assignment]

    @field_validator("chat_model")
    @classmethod
    def _no_empty_model(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("chat_model은 빈 문자열이 허용되지 않는다")
        return v


def _state(global_store: SettingsStore, mine: SettingsStore, is_owner: bool) -> SettingsState:
    return SettingsState(
        max_inflight=global_store.get(_KEY_INFLIGHT, DEFAULT_MAX_INFLIGHT),
        chat_model=mine.get(_KEY_CHAT_MODEL, DEFAULT_CHAT_MODEL),
        chat_turn_timeout_sec=mine.get(_KEY_TURN_TIMEOUT, DEFAULT_CHAT_TURN_TIMEOUT_SEC),
        max_inflight_editable=is_owner,
    )


@router.get("/settings", response_model=SettingsState)
def get_settings_state(
    store: SettingsStore = Depends(get_settings),
    mine: SettingsStore = Depends(get_user_settings),
    user=Depends(get_current_user),
) -> SettingsState:
    return _state(store, mine, user.role == "owner")


@router.put("/settings", response_model=SettingsState)
def put_settings_state(
    patch: SettingsPatch,
    store: SettingsStore = Depends(get_settings),
    mine: SettingsStore = Depends(get_user_settings),
    user=Depends(get_current_user),
    kis_client=Depends(get_kis_client),
) -> SettingsState:
    is_owner = user.role == "owner"
    if patch.max_inflight is not None:
        if not is_owner:
            # 조용히 무시하지 않는다 — 바꾼 줄 알고 있는 것이 더 나쁘다.
            raise HTTPException(
                status_code=403,
                detail="동시 요청 수는 공유 자원 정책이라 소유자만 변경할 수 있습니다.",
            )
        store.set(_KEY_INFLIGHT, patch.max_inflight)
        kis_client.set_limit(patch.max_inflight)
    if patch.chat_model is not None:
        # 어댑터가 매 턴 재조회 — 다음 턴부터 반영
        mine.set(_KEY_CHAT_MODEL, patch.chat_model)
    if patch.chat_turn_timeout_sec is not None:
        mine.set(_KEY_TURN_TIMEOUT, patch.chat_turn_timeout_sec)
    return _state(store, mine, is_owner)
