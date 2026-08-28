"""인증·세션 API — 부트스트랩 / 로그인 / 로그아웃 / 사용자 관리 (이슈 13 B·C항).

세션 토큰은 **HttpOnly 쿠키로만** 나간다. 응답 본문에 토큰을 싣지 않는다 —
본문에 실리는 순간 XSS 한 번이 곧 세션 탈취가 되고, HttpOnly의 의미가 사라진다.

인증 강제는 이 라우터가 아니라 앱 레벨 게이트(`accounts/gate.py`)가 한다.
여기 있는 라우트도 같은 게이트를 통과한다 — 공개 경로 4개만 화이트리스트.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from ..accounts.gate import SCOPE_TOKEN_KEY
from ..accounts.sessions import SESSION_COOKIE_NAME
from ..accounts.service import AccountService
from ..accounts.store import (
    AccountError,
    LastOwnerError,
    OwnerExistsError,
    PublicUser,
    UsernameTakenError,
    UserNotFoundError,
)
from ..dependencies import get_accounts, get_current_user, require_owner

router = APIRouter()

# 소유자 전용 라우트용 서브 라우터 — **인가의 진짜 판정점**.
#
# 게이트(`accounts/gate.py`)도 같은 경로를 소유자 전용으로 알고 있지만, 그건
# 라우팅 이전에 도는 경로 문자열 대조라 "경로가 바뀌면 따라오지 못한다"는 약점이
# 구조적으로 있다(실제로 root_path 아래에서 fail-open으로 새는 사고가 있었다).
# 그래서 판정을 **라우터에 붙여** 경로가 어디로 옮겨가든 함께 움직이게 한다.
# 게이트 쪽 목록은 이제 "중복이지만 무해한 1차 필터"다.
owner_router = APIRouter(dependencies=[Depends(require_owner)])


class Credentials(BaseModel):
    username: str
    password: str


class UserPatch(BaseModel):
    disabled: bool | None = None
    password: str | None = None


def _cookie_secure() -> bool:
    """개발 기본은 http라 off. 배포에서 https를 쓸 때 켠다.

    판정은 ``deployment.cookie_secure_enabled`` 하나만 본다 — 같은 보안 플래그를
    두 곳에서 해석하면 언젠가 한쪽만 고쳐진다. 기동 시 "비루프백인데 이게 꺼져
    있다"는 경고도 같은 함수를 근거로 나간다 (이슈 17 B항).
    """
    from ..deployment import cookie_secure_enabled

    return cookie_secure_enabled()


def _set_session_cookie(response: Response, token: str, accounts: AccountService) -> None:
    max_age = int(accounts.sessions.ttl.total_seconds())
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(),
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")


def _token_of(request: Request) -> str | None:
    # 게이트가 심어 둔 값이 우선(공개 경로에선 비어 있어 쿠키를 직접 읽는다).
    return request.scope.get(SCOPE_TOKEN_KEY) or request.cookies.get(SESSION_COOKIE_NAME)


# ── 공개 경로 (gate.PUBLIC_ROUTES와 일치해야 한다) ──


@router.get("/auth/state")
def auth_state(request: Request, accounts: AccountService = Depends(get_accounts)) -> dict:
    """로그인 화면이 무엇을 그릴지 결정하는 유일한 공개 정보.

    "부트스트랩이 필요한가 / 이미 로그인했는가"만 알려 준다 —
    사용자 목록·이름은 미인증 상태에서 노출하지 않는다.
    """
    return accounts.state(_token_of(request)).model_dump(mode="json")


@router.post("/auth/bootstrap", status_code=201)
def bootstrap(
    body: Credentials,
    response: Response,
    accounts: AccountService = Depends(get_accounts),
) -> dict:
    """최초 1회 소유자 생성. 소유자가 이미 있으면 409 — 재실행 계정 탈취 차단."""
    try:
        token, user = accounts.bootstrap_owner(body.username, body.password)
    except OwnerExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _set_session_cookie(response, token, accounts)
    return user.model_dump(mode="json")


@router.post("/auth/login")
def login(
    body: Credentials,
    response: Response,
    accounts: AccountService = Depends(get_accounts),
) -> dict:
    try:
        result = accounts.login(body.username, body.password)
    except AccountError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result is None:
        # 사용자 없음/비밀번호 불일치/비활성을 구분하지 않는다 — 계정 열거 방지.
        raise HTTPException(status_code=401, detail="사용자명 또는 비밀번호가 올바르지 않습니다.")
    token, user = result
    _set_session_cookie(response, token, accounts)
    return user.model_dump(mode="json")


# ── 인증 필요 ──


@router.post("/auth/logout")
def logout(
    request: Request,
    response: Response,
    accounts: AccountService = Depends(get_accounts),
) -> dict:
    accounts.logout(_token_of(request))
    _clear_session_cookie(response)
    return {"ok": True}


@router.get("/auth/me")
def me(user: PublicUser = Depends(get_current_user)) -> dict:
    return user.model_dump(mode="json")


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/password")
def change_password(
    body: PasswordChange,
    response: Response,
    user: PublicUser = Depends(get_current_user),
    accounts: AccountService = Depends(get_accounts),
) -> dict:
    """본인 비밀번호 변경 — 전 역할, 현재 비밀번호 확인 필수.

    성공하면 다른 기기의 세션은 전부 죽고(``set_password``의 탈취 대응 경로),
    본인 기기는 응답의 새 세션 쿠키로 로그인이 유지된다. 확인 실패는 로그인과
    같은 401 문구 규칙 — 다만 여기서는 대상이 자기 자신뿐이라 열거 우려가 없어
    "현재 비밀번호"라고 정확히 말해 준다.
    """
    try:
        token = accounts.change_own_password(
            user.username, body.current_password, body.new_password
        )
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if token is None:
        raise HTTPException(status_code=401, detail="현재 비밀번호가 올바르지 않습니다.")
    _set_session_cookie(response, token, accounts)
    return user.model_dump(mode="json")


# ── 소유자 전용 (게이트의 OWNER_ONLY_ROUTES가 role을 강제) ──


@owner_router.get("/auth/users")
def list_users(accounts: AccountService = Depends(get_accounts)) -> list[dict]:
    return [u.model_dump(mode="json") for u in accounts.users.list()]


@owner_router.post("/auth/users", status_code=201)
def create_user(
    body: Credentials, accounts: AccountService = Depends(get_accounts)
) -> dict:
    try:
        user = accounts.create_member(body.username, body.password)
    except UsernameTakenError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return user.model_dump(mode="json")


@owner_router.delete("/auth/users/{user_id}", status_code=204)
def delete_user(
    user_id: str, accounts: AccountService = Depends(get_accounts)
) -> Response:
    try:
        deleted = accounts.delete_user(user_id)
    except LastOwnerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    return Response(status_code=204)


@owner_router.patch("/auth/users/{user_id}")
def patch_user(
    user_id: str, body: UserPatch, accounts: AccountService = Depends(get_accounts)
) -> dict:
    try:
        if body.disabled is not None:
            accounts.set_disabled(user_id, body.disabled)
        if body.password is not None:
            accounts.set_password(user_id, body.password)
    except LastOwnerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UserNotFoundError as exc:
        # 없는 사용자는 "입력이 틀렸다"(422)가 아니라 "그런 게 없다"(404) —
        # 같은 파일 DELETE와 같은 답. 이전에는 `except AccountError`가 먼저
        # 삼켜 detail이 예외 문자열(=user_id)뿐인 422가 나갔다.
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.") from exc
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user = accounts.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    return PublicUser.of(user).model_dump(mode="json")


# 소유자 전용 라우트를 같은 prefix로 합류시킨다 — main.py는 router 하나만 include한다.
router.include_router(owner_router)
