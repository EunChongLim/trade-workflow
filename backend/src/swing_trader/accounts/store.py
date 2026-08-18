"""UserStore — 사용자 레코드 영속 (이슈 13 A항).

`.cache/users.json` 단일 JSON. atomic write + ``threading.Lock``은
`SettingsStore`/`WorkspaceStore` 패턴을 그대로 따른다.

**id 계약** (이슈 14·15·16이 이 위에 올라간다):
  - ``id`` = 생성 시점 username을 소문자로 정규화한 slug. 이후 **불변**이다.
  - 문자 집합은 ``[a-z0-9_-]`` (3~32자, 첫 글자는 영숫자) — 파일 경로·JSON 키·
    워크스페이스 접두사 어디에 넣어도 안전하고, 인코딩이 필요 없다.
  - username은 표시용이라 대소문자를 보존하지만, 중복 판정은 id 기준이다.

**role 계약**: ``owner`` | ``member``. ``owner``는 정확히 1명이고 삭제·비활성
불가(마지막 소유자 보호). 소유자가 없으면 앱은 잠긴 채 부트스트랩을 기다린다.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from .passwords import hash_password, new_salt, verify_password

Role = Literal["owner", "member"]

# username 규약 — 정규화하면 그대로 id가 된다. 3~32자, 첫 글자는 영숫자.
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$")
# 사용자 부재/비활성 시 타이밍을 맞추기 위한 고정 salt. 어떤 계정과도 무관하고
# 결과를 버리므로 비밀이 아니다 — 목적은 "scrypt를 한 번 돌았다"는 시간뿐.
_DUMMY_SALT = bytes(range(16))

# 사람이 외우는 비밀번호의 하한. 형태 규칙(대문자/기호 강제)은 두지 않는다 —
# 길이 외 규칙은 사용자를 예측 가능한 패턴으로 몰아 오히려 약하게 만든다.
MIN_PASSWORD_LENGTH = 8


class AccountError(Exception):
    """계정 도메인 오류의 공통 조상 — API 경계가 이 하나로 잡는다."""


class UserStoreCorruptError(AccountError):
    """users.json이 읽히지 않는다. 빈 저장소로 회복하지 **않는다**."""


class InvalidUsernameError(AccountError):
    pass


class WeakPasswordError(AccountError):
    pass


class UsernameTakenError(AccountError):
    pass


class OwnerExistsError(AccountError):
    """소유자가 이미 있다(또는 아직 없어서 member를 만들 수 없다)."""


class LastOwnerError(AccountError):
    pass


class UserNotFoundError(AccountError):
    pass


def normalize_user_id(username: str) -> str:
    """username → 불변 id. 소문자화만 한다(문자 집합은 이미 제한적)."""
    return username.lower()


def validate_username(username: str) -> None:
    if not USERNAME_PATTERN.fullmatch(username or ""):
        raise InvalidUsernameError(
            "사용자명은 영문/숫자로 시작하는 3~32자의 [A-Za-z0-9_-] 조합이어야 합니다."
        )


def validate_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"비밀번호는 최소 {MIN_PASSWORD_LENGTH}자 이상이어야 합니다."
        )


class UserRecord(BaseModel):
    """영속 레코드. **API 응답에 그대로 실지 말 것** — 해시·salt가 들어 있다."""

    id: str
    username: str
    password_hash: str
    salt: str
    role: Role
    created_at: datetime
    disabled: bool = False


class PublicUser(BaseModel):
    """외부(API·로그)로 나가는 형태. 비밀 필드가 구조적으로 없다."""

    id: str
    username: str
    role: Role
    created_at: datetime
    disabled: bool = False

    @classmethod
    def of(cls, rec: UserRecord) -> "PublicUser":
        return cls(
            id=rec.id,
            username=rec.username,
            role=rec.role,
            created_at=rec.created_at,
            disabled=rec.disabled,
        )


class UserStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._corrupt = False
        self._users: dict[str, UserRecord] = self._load()

    # ── 영속 ──

    def _load(self) -> dict[str, UserRecord]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError:
            # 읽기 실패는 "파일이 없다"와 구분한다 — 권한/IO 문제로 비어 보이면
            # 그 순간 부트스트랩이 열려 계정 탈취 경로가 된다.
            self._corrupt = True
            return {}
        try:
            data = json.loads(raw)
            records = data["users"]
            parsed = [UserRecord.model_validate(r) for r in records]
        except Exception:
            self._corrupt = True
            return {}
        return {r.id: r for r in parsed}

    def _write_locked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "users": [
                json.loads(r.model_dump_json()) for r in self._sorted_locked()
            ]
        }
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self._path)

    def _sorted_locked(self) -> list[UserRecord]:
        return [self._users[k] for k in sorted(self._users)]

    def _guard_corrupt(self) -> None:
        if self._corrupt:
            raise UserStoreCorruptError(
                f"사용자 저장소({self._path})를 읽을 수 없습니다. "
                "파일을 복구하거나 삭제한 뒤 앱을 재시작하세요."
            )

    @property
    def corrupt(self) -> bool:
        return self._corrupt

    # ── 조회 ──

    def get(self, user_id: str) -> UserRecord | None:
        with self._lock:
            return self._users.get(normalize_user_id(user_id))

    def owner(self) -> UserRecord | None:
        with self._lock:
            return next((u for u in self._sorted_locked() if u.role == "owner"), None)

    def list(self) -> list[PublicUser]:
        with self._lock:
            return [PublicUser.of(r) for r in self._sorted_locked()]

    def has_owner(self) -> bool:
        return self.owner() is not None

    # ── 생성 ──

    def create_owner(self, username: str, password: str) -> UserRecord:
        return self._create(username, password, role="owner")

    def create_member(self, username: str, password: str) -> UserRecord:
        return self._create(username, password, role="member")

    def _create(self, username: str, password: str, *, role: Role) -> UserRecord:
        self._guard_corrupt()
        validate_username(username)
        validate_password(password)
        user_id = normalize_user_id(username)
        with self._lock:
            existing_owner = any(u.role == "owner" for u in self._users.values())
            if role == "owner" and existing_owner:
                raise OwnerExistsError(
                    "소유자 계정이 이미 존재합니다 — 부트스트랩은 1회만 가능합니다."
                )
            if role == "member" and not existing_owner:
                raise OwnerExistsError(
                    "소유자 계정이 먼저 생성돼야 합니다."
                )
            if user_id in self._users:
                raise UsernameTakenError(f"이미 사용 중인 사용자명입니다: {username}")
            salt = new_salt()
            rec = UserRecord(
                id=user_id,
                username=username,
                password_hash=hash_password(password, salt),
                salt=salt.hex(),
                role=role,
                created_at=datetime.now(timezone.utc),
                disabled=False,
            )
            self._users[user_id] = rec
            self._write_locked()
            return rec

    # ── 변경 ──

    def set_password(self, user_id: str, password: str) -> None:
        self._guard_corrupt()
        validate_password(password)
        uid = normalize_user_id(user_id)
        with self._lock:
            rec = self._users.get(uid)
            if rec is None:
                raise UserNotFoundError(user_id)
            salt = new_salt()
            self._users[uid] = rec.model_copy(
                update={"password_hash": hash_password(password, salt), "salt": salt.hex()}
            )
            self._write_locked()

    def set_disabled(self, user_id: str, disabled: bool) -> None:
        self._guard_corrupt()
        uid = normalize_user_id(user_id)
        with self._lock:
            rec = self._users.get(uid)
            if rec is None:
                raise UserNotFoundError(user_id)
            if disabled and rec.role == "owner":
                raise LastOwnerError("소유자 계정은 비활성화할 수 없습니다.")
            self._users[uid] = rec.model_copy(update={"disabled": disabled})
            self._write_locked()

    def delete(self, user_id: str) -> bool:
        self._guard_corrupt()
        uid = normalize_user_id(user_id)
        with self._lock:
            rec = self._users.get(uid)
            if rec is None:
                return False
            if rec.role == "owner":
                raise LastOwnerError("소유자 계정은 삭제할 수 없습니다.")
            del self._users[uid]
            self._write_locked()
            return True

    # ── 인증 ──

    def authenticate(self, username: str, password: str) -> UserRecord | None:
        """자격이 맞고 비활성이 아니면 레코드, 아니면 None.

        "사용자 없음"과 "비밀번호 불일치"를 구분해 돌려주지 않는다 —
        사용자명 열거를 막기 위해서다.

        **응답 시간도 구분되면 안 된다.** 사용자가 없을 때 그냥 None을 돌려주면
        scrypt를 아예 돌지 않아 즉시 반환되고, 존재하는 사용자는 수백 ms가 걸린다.
        메시지가 같아도 그 시간 차이가 사용자 존재를 완벽하게 알려 준다(실측
        212ms vs 0.00ms). 그래서 부재/비활성 경로에서도 더미 salt로 해시를
        **1회 돌려** 비용을 맞춘다.
        """
        self._guard_corrupt()
        rec = self.get(username)
        if rec is None or rec.disabled:
            hash_password(password, _DUMMY_SALT)  # 타이밍 균등화 — 결과는 버린다
            return None
        if not verify_password(password, rec.salt, rec.password_hash):
            return None
        return rec
