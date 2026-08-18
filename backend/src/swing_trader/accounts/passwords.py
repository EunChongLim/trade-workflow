"""비밀번호 해시 — stdlib ``hashlib.scrypt`` 단독 (이슈 13 A항).

외부 의존성 금지 제약이라 bcrypt/argon2/passlib를 쓰지 않는다. scrypt는
CPython stdlib(OpenSSL 경유)에 있고 메모리 하드라 GPU 무차별 대입에 강하다.

저장 형태는 ``salt``(hex) + ``password_hash``(hex) 두 필드로 나눈다 —
평문·가역 암호화는 어디에도 두지 않는다. 비교는 ``hmac.compare_digest``로
타이밍 차이를 없앤다.

파라미터를 레코드에 같이 저장하지 않는 이유: 지금은 단일 앱·단일 파라미터라
버전 축이 없다. 나중에 올릴 때는 `n`을 레코드에 실은 새 필드를 추가하고
로그인 성공 시 재해시하는 경로를 붙이면 된다 (지금 만들면 투기적 seam).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

# n=2**14, r=8, p=1 → 약 16MB·수십 ms. 로그인은 사람 속도라 이 정도가 적당하고,
# 테스트 픽스처가 세션당 1회만 해시하도록 짜여 있어 게이트 시간에 영향이 없다.
SCRYPT_PARAMS: dict[str, int] = {
    "n": 2**14,
    "r": 8,
    "p": 1,
    "dklen": 32,
    # OpenSSL 기본 maxmem(32MB)은 위 파라미터에 아슬아슬하다 — 넉넉히 잡는다.
    "maxmem": 64 * 1024 * 1024,
}

SALT_BYTES = 16


def new_salt() -> bytes:
    return secrets.token_bytes(SALT_BYTES)


def hash_password(password: str, salt: bytes) -> str:
    """scrypt 파생 키를 hex 문자열로. 평문은 반환값에 남지 않는다."""
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, **SCRYPT_PARAMS)
    return digest.hex()


def verify_password(password: str, salt_hex: str, password_hash: str) -> bool:
    """저장된 salt/hash와 대조. 손상 레코드는 예외 대신 False.

    사용자 편집 가능한 파일이 시스템 경계라 hex 파싱 실패가 로그인 경로를
    500으로 터뜨리면 안 된다 — 그냥 "이 자격은 맞지 않는다"로 취급한다.
    """
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    if not salt or not password_hash:
        return False
    return hmac.compare_digest(hash_password(password, salt), password_hash)
