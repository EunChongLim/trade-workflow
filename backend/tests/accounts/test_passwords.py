"""비밀번호 해시 — stdlib ``hashlib.scrypt`` 단독 (이슈 13 A항, 외부 의존성 금지)."""

from __future__ import annotations

from swing_trader.accounts.passwords import (
    SCRYPT_PARAMS,
    hash_password,
    new_salt,
    verify_password,
)


def test_salt_is_16_bytes_and_random():
    a, b = new_salt(), new_salt()
    assert len(a) == 16 and len(b) == 16
    assert a != b


def test_hash_is_deterministic_for_same_salt():
    salt = new_salt()
    assert hash_password("hunter2!", salt) == hash_password("hunter2!", salt)


def test_hash_differs_for_different_salt():
    assert hash_password("hunter2!", new_salt()) != hash_password("hunter2!", new_salt())


def test_verify_accepts_correct_and_rejects_wrong():
    salt = new_salt()
    digest = hash_password("hunter2!", salt)
    assert verify_password("hunter2!", salt.hex(), digest) is True
    assert verify_password("hunter3!", salt.hex(), digest) is False


def test_verify_survives_garbage_stored_values():
    """손상된 레코드가 예외로 로그인 경로를 깨지 않는다 — 조용히 실패."""
    assert verify_password("x", "not-hex", "also-not-hex") is False
    assert verify_password("x", "", "") is False


def test_hash_is_hex_of_expected_length():
    digest = hash_password("hunter2!", new_salt())
    assert len(digest) == SCRYPT_PARAMS["dklen"] * 2
    int(digest, 16)  # hex parse — 실패하면 ValueError


def test_password_never_appears_in_digest():
    """평문이 저장 값 어디에도 남지 않는다 (이슈 13 제약)."""
    salt = new_salt()
    assert "hunter2!" not in hash_password("hunter2!", salt)
    assert "hunter2!" not in salt.hex()
