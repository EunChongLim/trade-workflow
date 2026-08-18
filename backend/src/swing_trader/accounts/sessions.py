"""SessionStore — 서버측 세션 저장소 (이슈 13 C항).

**파일 영속을 고른 이유**: 개발 기동이 ``uvicorn --reload``라 코드를 한 줄
저장할 때마다 프로세스가 재시작된다. 메모리 세션이면 그때마다 로그아웃되고,
그 불편이 결국 "게이트를 잠깐 끄자"로 이어진다 — 인증을 실제로 지키려면
재기동을 견뎌야 한다. 형태는 `SettingsStore` 패턴(atomic write +
``threading.Lock`` + 손상 회복)을 따른다.

**재기동 정책**: 세션은 살아남는다. 무효화는 (a) 만료, (b) 명시 로그아웃,
(c) ``revoke_user``(계정 비활성/삭제/비밀번호 변경) 세 경로뿐이다.

**저장 값**: 원문 토큰이 아니라 sha256 다이제스트만 적는다. 파일이 새더라도
그것만으로는 세션을 재생할 수 없다(비밀번호 해시와 같은 이유).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel

# 30일 — 1인~소수 인원 도구라 재로그인 빈도가 낮은 쪽이 낫다.
# 환경변수로 조절 가능(운영 노브라 UI 설정 모달 대신 env에 둔다).
DEFAULT_SESSION_TTL_DAYS = 30
# ``secrets.token_urlsafe(32)`` → 43자 URL-safe 문자열 = 256비트 엔트로피.
TOKEN_BYTES = 32

SESSION_COOKIE_NAME = "swing_trader_session"


def default_ttl() -> timedelta:
    raw = os.environ.get("SWING_TRADER_SESSION_TTL_DAYS", "")
    try:
        days = int(raw)
    except ValueError:
        days = DEFAULT_SESSION_TTL_DAYS
    return timedelta(days=days if days > 0 else DEFAULT_SESSION_TTL_DAYS)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionRecord(BaseModel):
    token_hash: str
    user_id: str
    created_at: datetime
    expires_at: datetime


class SessionStore:
    def __init__(
        self,
        path: Path,
        *,
        ttl: timedelta | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._path = Path(path)
        self._ttl = ttl or default_ttl()
        self._now: Callable[[], datetime] = now_fn or (
            lambda: datetime.now(timezone.utc)
        )
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionRecord] = self._load()

    @property
    def ttl(self) -> timedelta:
        """쿠키 max-age를 세션 만료와 같은 값으로 맞추기 위한 공개 계약."""
        return self._ttl

    def _load(self) -> dict[str, SessionRecord]:
        # 손상은 빈 저장소로 회복한다 — users.json과 달리 세션은 잃어도
        # 최악이 "전원 재로그인"이고, 새 권한이 생기지 않는다.
        try:
            raw = self._path.read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            return {}
        try:
            parsed = [
                SessionRecord.model_validate(r) for r in json.loads(raw)["sessions"]
            ]
        except Exception:
            return {}
        return {r.token_hash: r for r in parsed}

    def _write_locked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "sessions": [
                json.loads(r.model_dump_json())
                for r in sorted(self._sessions.values(), key=lambda r: r.created_at)
            ]
        }
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self._path)

    def _prune_locked(self) -> int:
        now = self._now()
        dead = [k for k, r in self._sessions.items() if r.expires_at <= now]
        for k in dead:
            del self._sessions[k]
        return len(dead)

    def issue(self, user_id: str) -> str:
        """새 세션 토큰(원문)을 발급. 원문은 반환값에만 존재한다."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = self._now()
        rec = SessionRecord(
            token_hash=token_digest(token),
            user_id=user_id,
            created_at=now,
            expires_at=now + self._ttl,
        )
        with self._lock:
            self._prune_locked()
            self._sessions[rec.token_hash] = rec
            self._write_locked()
        return token

    def resolve(self, token: str | None) -> SessionRecord | None:
        if not token:
            return None
        digest = token_digest(token)
        with self._lock:
            rec = self._sessions.get(digest)
            if rec is None:
                return None
            if rec.expires_at <= self._now():
                self._prune_locked()
                self._write_locked()
                return None
            return rec

    def revoke(self, token: str | None) -> bool:
        if not token:
            return False
        digest = token_digest(token)
        with self._lock:
            if self._sessions.pop(digest, None) is None:
                return False
            self._write_locked()
            return True

    def revoke_user(self, user_id: str) -> int:
        """해당 사용자의 모든 세션 무효화 — 비활성/삭제/비밀번호 변경 시."""
        with self._lock:
            dead = [k for k, r in self._sessions.items() if r.user_id == user_id]
            for k in dead:
                del self._sessions[k]
            if dead:
                self._write_locked()
            return len(dead)
