"""설정 API — 전역 인프라 정책과 개인 취향을 **다른 저장소로** 가른다 (이슈 14 C항).

| 키 | 어디에 | 왜 |
|---|---|---|
| `max_inflight` | 전역(`.cache/settings.json`) · **소유자만 변경** | KIS 동시 in-flight 캡은 공유 KisClient 하나에 걸리는 공유 자원 정책이다. 멤버가 바꾸면 남의 실행 속도·레이트 한도에 영향을 준다 (ADR 0004 "추가") |
| `chat_model` | 개인(`.cache/users/<id>/settings.json`) | 자기 대화에만 적용. 비용도 소유자 구독 공유라 정책 차이가 없다 |
| `chat_turn_timeout_sec` | 개인 | 턴 락이 사용자별이라(이슈 14 A항) 남의 턴을 늘리지 않는다 |
| `autotrade_notify_chat_id` | 전역 · **소유자 전용** | 무인 자동매매 결과가 날아갈 채널. 거래 평면이라 소유자만(이슈 15 D항) — 멤버에게는 응답에 아예 담기지 않는다 |

GET: 현재 설정 + `max_inflight_editable`(소유자 여부 — UI가 잠금 표시에 쓴다).
PUT: 검증 → 저장소 영속 → (max_inflight만) 공유 KisClient에 라이브 적용.
잘못된 값은 422, 멤버의 `max_inflight`·`autotrade_notify_chat_id` 변경 시도는
403(저장·적용 모두 없음).

chat_model·chat_turn_timeout_sec은 다음 턴부터 반영(어댑터가 매 턴 재조회).

## 자동매매 알림 (이슈 D)

리뷰어 실측으로 드러난 구멍: chat_id를 넣을 **화면이 없어** 모든 알림이
"생략 — chat_id 미설정" 한 줄로 끝나고 있었다. 이 저장소의 기록된 선호는
"설정 노브는 env가 아니라 UI 모달"이므로 여기서 세 가지를 준다.

1. `autotrade_notify_chat_id` 읽기/쓰기 — **마스킹하지 않는다**. chat_id는
   채널 식별자이지 비밀이 아니다. 봇 **토큰**은 여전히 env 전용이고 값이
   응답에 실리지 않는다(`bot_token_set` 불리언만).
2. 지금 알림이 실제로 켜져 있는지 — `effective_chat_id`·`source`. 화면이
   "설정했다"가 아니라 "**지금 어디로 간다**"를 말할 수 있어야 한다.
3. `POST /settings/autotrade-notify/test` — 실제로 한 줄 보내 본다.
   **자동으로 절대 보내지 않는다**(명시적 버튼만). 소유자 전용.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt, field_validator

from ..autotrade.report import (
    ENV_CHAT_ID,
    SETTING_KEY_CHAT_ID,
    env_chat_id,
    normalize_chat_id,
    resolve_chat_id,
    setting_chat_id,
)
from ..dependencies import (
    get_current_user,
    get_kis_client,
    get_settings,
    get_user_settings,
    require_owner,
)
from ..kis_reload import maybe_reload_kis
from ..settings import DEFAULT_MAX_INFLIGHT, DEFAULT_CHAT_MODEL, DEFAULT_CHAT_TURN_TIMEOUT_SEC, SettingsStore

router = APIRouter()

_KEY_INFLIGHT = "max_inflight"
_KEY_CHAT_MODEL = "chat_model"
_KEY_TURN_TIMEOUT = "chat_turn_timeout_sec"

# [테스트 전송]이 실제로 보내는 한 줄. 자동매매 알림과 같은 봇·같은 채널이라
# 사용자가 "이 채널로 온다"를 눈으로 확인하는 것이 이 기능의 전부다.
TEST_MESSAGE = (
    "[자동매매·알림 테스트] 이 메시지가 보이면 알림 채널이 살아 있습니다.\n"
    "실행 결과·주문 거부·중지 알림이 이 채널로 옵니다."
)


class AutotradeNotifyState(BaseModel):
    """자동매매 알림 채널의 **현재 실상** — 소유자에게만 실린다.

    `chat_id`(설정)와 `env_chat_id`(폴백)를 따로 보여주는 이유: 둘이 다를 때
    "왜 저기로 가지?"가 화면만 보고 풀려야 한다. `source`가 승자를 말한다.
    """

    # 설정에 저장된 값. "" = 미설정. 비밀이 아니라 마스킹하지 않는다.
    chat_id: str
    # TELEGRAM_NOTIFY_CHAT_ID 폴백 값. "" = 미설정.
    env_chat_id: str
    # 지금 실제로 알림이 날아갈 대상. "" = **알림 꺼짐**.
    effective_chat_id: str
    # 누가 이겼나 — "setting" | "env" | None(둘 다 없음).
    source: str | None
    # 봇 토큰 존재 여부만. 값은 어떤 경로로도 응답에 싣지 않는다.
    bot_token_set: bool
    # 폴백 환경변수 이름 — 화면 안내가 문자열을 하드코딩하지 않도록.
    env_var: str = ENV_CHAT_ID


class SettingsState(BaseModel):
    max_inflight: int
    # 현재 저장된 chat_model (기본값은 DEFAULT_CHAT_MODEL)
    chat_model: str
    # 현재 저장된 chat_turn_timeout_sec (기본값은 DEFAULT_CHAT_TURN_TIMEOUT_SEC)
    chat_turn_timeout_sec: int
    # 이 사용자가 공유 자원 정책을 바꿀 수 있는가 (= 소유자인가).
    max_inflight_editable: bool = True
    # 거래 평면이라 **멤버에게는 None** — 화면에 섹션 자체가 안 그려진다.
    autotrade_notify: AutotradeNotifyState | None = None


class SettingsPatch(BaseModel):
    # StrictInt — bool/float/str 거부. ge=1 — ≤0 거부. (ADR: 명시적 거부)
    max_inflight: StrictInt = Field(default=None, ge=1)  # type: ignore[assignment]
    # None=미변경, 빈 문자열 거부
    chat_model: str | None = None
    # 30초 미만은 정상 턴도 끊는다 — 하한 30, 상한 1시간
    chat_turn_timeout_sec: StrictInt = Field(default=None, ge=30, le=3600)  # type: ignore[assignment]
    # None=미변경. **빈 문자열은 "알림 끄기"라 정상 값**이다 — 되돌릴 길이
    # 없으면 한 번 켠 알림을 화면에서 끌 수 없다.
    autotrade_notify_chat_id: str | None = None

    @field_validator("chat_model")
    @classmethod
    def _no_empty_model(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("chat_model은 빈 문자열이 허용되지 않는다")
        return v

    @field_validator("autotrade_notify_chat_id")
    @classmethod
    def _valid_chat_id(cls, v: str | None) -> str | None:
        # 형식 검증을 저장 시점에 한다 — 틀린 값을 받아 두면 사고 당일에야
        # "텔레그램 400"으로 알게 된다. 여기서 막으면 화면에서 바로 안다.
        return None if v is None else normalize_chat_id(v)


class NotifyTestResult(BaseModel):
    """[테스트 전송] 결과 — 성공/실패와 **사람이 읽는 사유**."""

    ok: bool
    reason: str
    detail: str
    # 어디로 보내려 했는지. 비밀이 아니라 그대로 보여 준다("" = 대상 없음).
    chat_id: str = ""


def _notify_state(global_store: SettingsStore) -> AutotradeNotifyState:
    # 지연 import — 노드 라이브러리(pandas·httpx)를 설정 라우터가 import 시점에
    # 끌어오지 않게 한다. 나머지 이유는 없다.
    from ..nodes.library.notify import bot_token_is_set

    stored = setting_chat_id(global_store)
    from_env = env_chat_id()
    effective = stored or from_env
    return AutotradeNotifyState(
        chat_id=stored,
        env_chat_id=from_env,
        effective_chat_id=effective,
        source=("setting" if stored else ("env" if from_env else None)),
        bot_token_set=bot_token_is_set(),
    )


def _state(global_store: SettingsStore, mine: SettingsStore, is_owner: bool) -> SettingsState:
    return SettingsState(
        max_inflight=global_store.get(_KEY_INFLIGHT, DEFAULT_MAX_INFLIGHT),
        chat_model=mine.get(_KEY_CHAT_MODEL, DEFAULT_CHAT_MODEL),
        chat_turn_timeout_sec=mine.get(_KEY_TURN_TIMEOUT, DEFAULT_CHAT_TURN_TIMEOUT_SEC),
        max_inflight_editable=is_owner,
        autotrade_notify=_notify_state(global_store) if is_owner else None,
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
    if patch.autotrade_notify_chat_id is not None:
        if not is_owner:
            # max_inflight와 같은 이유로 조용히 무시하지 않는다 — 거래 평면은
            # 소유자 전용이고, "바꾼 줄 알고 있는" 상태가 더 나쁘다.
            raise HTTPException(
                status_code=403,
                detail="자동매매 알림 대상은 거래 평면 설정이라 소유자만 변경할 수 있습니다.",
            )
        store.set(SETTING_KEY_CHAT_ID, patch.autotrade_notify_chat_id)
    return _state(store, mine, is_owner)


@router.post("/settings/autotrade-notify/test", response_model=NotifyTestResult)
def post_autotrade_notify_test(
    store: SettingsStore = Depends(get_settings),
    _owner=Depends(require_owner),
) -> NotifyTestResult:
    """실제로 텔레그램 한 줄을 보내 본다 — **명시적 버튼에서만** 호출된다.

    설정만 해 두고 되는지 모르면 의미가 없다는 것이 이 엔드포인트의 전부다.
    자동 호출 지점은 하나도 없다(저장 시에도 보내지 않는다) — 설정 화면을
    열었다는 이유로 사용자 채널에 메시지가 쌓이면 그게 사고다.
    """
    chat_id = resolve_chat_id(store)
    if not chat_id:
        return NotifyTestResult(
            ok=False,
            reason="no_chat_id",
            detail=(
                "알림 대상 chat_id가 비어 있어 보낼 곳이 없습니다 — 위 입력란에 "
                f"채우고 [저장]한 뒤 다시 시도하세요(또는 {ENV_CHAT_ID} 환경변수)."
            ),
        )
    from ..nodes.library.notify import send_telegram_message_detailed

    result = send_telegram_message_detailed(chat_id, TEST_MESSAGE)
    return NotifyTestResult(
        ok=result.ok, reason=result.reason, detail=result.detail, chat_id=chat_id
    )


# ── 런타임 API 키 (env-keys) — 동적 노드의 키 등록 (ADR 0015 동반 면) ─────────
# 노드가 빌드 잡으로 늘어나면 필요한 외부 API 키도 늘어난다. .env 손편집 대신
# 설정 모달 표에서 관리하고 os.environ에 핫 반영한다(env_keys.EnvKeyStore).
# 소유자 전용 — os.environ은 프로세스 전역이라 멤버가 바꾸면 전원의 실행에
# 영향을 준다(max_inflight와 같은 이유, 단 이쪽은 읽기도 잠근다 — 비밀이라).


def _env_keys_or_503(request):
    store = getattr(request.app.state, "env_keys", None)
    if store is None:
        raise HTTPException(status_code=503, detail="런타임 키 저장소가 배선되지 않았습니다")
    return store


class EnvKeyBody(BaseModel):
    name: str
    value: str


@router.get("/settings/env-keys")
def list_env_keys(request: Request, _owner=Depends(require_owner)) -> list[dict]:
    """실효 키 목록 — 스토어 키 + .env 키(출처 라벨), 마스킹 미리보기만.

    .env 키를 숨기면 "키가 하나도 없다"로 읽혀, 이미 유효한 키를 새 (잘못된)
    값으로 조용히 덮는 사고가 난다(2026-08-28 NAVER 401 실사고).
    """
    return _env_keys_or_503(request).list_effective()


@router.put("/settings/env-keys")
def put_env_key(
    body: EnvKeyBody, request: Request, _owner=Depends(require_owner)
) -> list[dict]:
    """추가/수정 — 저장과 동시에 os.environ 핫 반영(재시작 불필요). 갱신 목록 반환."""
    store = _env_keys_or_503(request)
    try:
        store.set(body.name, body.value)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    # os.environ 반영이 끝난 뒤 — KIS 키면 살아있는 클라이언트를 재조립한다
    # (이슈 07 후속: KIS만 기동 시 from_env 1회 조립이라 핫 반영이 안 통했다).
    maybe_reload_kis(request.app, body.name)
    return store.list_effective()


@router.delete("/settings/env-keys/{name}")
def delete_env_key(
    name: str, request: Request, _owner=Depends(require_owner)
) -> list[dict]:
    store = _env_keys_or_503(request)
    try:
        store.delete(name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    # 삭제도 자격증명 변경이다 — .env 폴백이 복원됐으면 그 키로, 없으면 데이터는
    # 마지막 유효 클라이언트 유지·거래는 None (kis_reload 모듈 docstring).
    maybe_reload_kis(request.app, name)
    return store.list_effective()
