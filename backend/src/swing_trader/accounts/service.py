"""AccountService — UserStore + SessionStore를 하나의 경계로 묶는다 (이슈 13).

라우터·게이트가 보는 표면은 이것 하나다. 저장소 두 개를 따로 들고 다니면
"세션은 지웠는데 사용자는 비활성인" 같은 어긋난 상태가 호출자마다 생긴다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from .sessions import SessionStore
from .store import (
    AccountError,
    PublicUser,
    UserStore,
    UserStoreCorruptError,
)


class AuthState(BaseModel):
    """로그인 화면이 무엇을 그릴지 결정하는 최소 정보 (공개 엔드포인트)."""

    # 소유자 계정이 아직 없다 → 부트스트랩 화면
    bootstrap_required: bool
    # 현재 요청이 유효한 세션을 갖고 있다
    authenticated: bool
    user: PublicUser | None = None
    # 저장소가 손상돼 잠긴 상태 — 부트스트랩도 로그인도 불가
    locked_reason: str | None = None


class AccountService:
    def __init__(
        self,
        root: Path,
        *,
        session_ttl: timedelta | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        root = Path(root)
        self.users = UserStore(root / "users.json")
        self.sessions = SessionStore(
            root / "sessions.json", ttl=session_ttl, now_fn=now_fn
        )

    # ── 상태 ──

    def state(self, token: str | None = None) -> AuthState:
        if self.users.corrupt:
            return AuthState(
                bootstrap_required=False,
                authenticated=False,
                locked_reason=(
                    "사용자 저장소를 읽을 수 없습니다. 서버의 .cache/users.json을 "
                    "복구하거나 삭제한 뒤 재시작하세요."
                ),
            )
        user = self.resolve(token)
        return AuthState(
            bootstrap_required=not self.users.has_owner(),
            authenticated=user is not None,
            user=user,
        )

    # ── 인증 ──

    def resolve(self, token: str | None) -> PublicUser | None:
        """세션 토큰 → 현재 사용자. 세션이 살아 있어도 계정 상태를 다시 본다.

        세션 발급 이후 비활성/삭제된 계정이 남은 쿠키로 계속 통과하면 안 된다.
        """
        if self.users.corrupt:
            return None
        rec = self.sessions.resolve(token)
        if rec is None:
            return None
        user = self.users.get(rec.user_id)
        if user is None or user.disabled:
            self.sessions.revoke(token)
            return None
        return PublicUser.of(user)

    def login(self, username: str, password: str) -> tuple[str, PublicUser] | None:
        user = self.users.authenticate(username, password)
        if user is None:
            return None
        return self.sessions.issue(user.id), PublicUser.of(user)

    def logout(self, token: str | None) -> bool:
        return self.sessions.revoke(token)

    # ── 부트스트랩 ──

    def bootstrap_owner(self, username: str, password: str) -> tuple[str, PublicUser]:
        """최초 1회 소유자 생성 + 즉시 로그인. 이미 있으면 OwnerExistsError."""
        user = self.users.create_owner(username, password)
        return self.sessions.issue(user.id), PublicUser.of(user)

    # ── 사용자 관리(소유자 전용 — 라우터가 role을 강제) ──

    def create_member(self, username: str, password: str) -> PublicUser:
        return PublicUser.of(self.users.create_member(username, password))

    def delete_user(self, user_id: str) -> bool:
        deleted = self.users.delete(user_id)
        if deleted:
            self.sessions.revoke_user(user_id)
        return deleted

    def set_disabled(self, user_id: str, disabled: bool) -> None:
        self.users.set_disabled(user_id, disabled)
        if disabled:
            self.sessions.revoke_user(user_id)

    def set_password(self, user_id: str, password: str) -> None:
        self.users.set_password(user_id, password)
        # 비밀번호를 바꾼 순간 옛 세션은 전부 죽는다 — 탈취 대응 경로.
        self.sessions.revoke_user(user_id)

    # ── 본인 비밀번호 변경(전 역할 — 라우터가 인증만 요구) ──

    def change_own_password(
        self, username: str, current_password: str, new_password: str
    ) -> str | None:
        """현재 비밀번호로 본인 확인 후 변경. 확인 실패면 None.

        변경은 ``set_password``를 그대로 탄다 — 새 비밀번호 검증(약하면
        WeakPasswordError가 세션을 건드리기 전에 던져진다)과 전 세션 폐기(탈취
        대응)가 소유자 재설정 경로와 한 가지 규칙이어야 한다. 다만 방금 자기
        비밀번호를 바꾼 사람까지 쫓아내는 것은 목적이 아니므로, 본인 기기용
        새 세션 토큰을 발급해 돌려준다.
        """
        user = self.users.authenticate(username, current_password)
        if user is None:
            return None
        self.set_password(user.id, new_password)
        return self.sessions.issue(user.id)


__all__ = [
    "AccountError",
    "AccountService",
    "AuthState",
    "PublicUser",
    "UserStoreCorruptError",
]
