"""UserStore — id·role 계약과 영속 (이슈 13 A항).

후속 이슈(14 저장소 격리 / 15 거래 평면 / 16 동시성)가 여기서 정한 ``id``를
경로·키의 축으로 쓴다. 그래서 id 규칙 테스트가 이 파일의 중심이다.
"""

from __future__ import annotations

import json

import pytest

from swing_trader.accounts.store import (
    UserStore,
    UserStoreCorruptError,
    InvalidUsernameError,
    LastOwnerError,
    OwnerExistsError,
    UsernameTakenError,
    WeakPasswordError,
    normalize_user_id,
)


def _store(tmp_path) -> UserStore:
    return UserStore(tmp_path / "users.json")


# ── id 계약 ──


@pytest.mark.parametrize(
    "username,expected",
    [("Eunchong", "eunchong"), ("owner", "owner"), ("A_b-1", "a_b-1")],
)
def test_id_is_lowercased_username(username, expected):
    assert normalize_user_id(username) == expected


def test_id_is_immutable_across_reload(tmp_path):
    s = _store(tmp_path)
    u = s.create_owner("Eunchong", "hunter2!!")
    assert u.id == "eunchong"
    again = UserStore(tmp_path / "users.json").get(u.id)
    assert again is not None and again.id == "eunchong"


@pytest.mark.parametrize(
    "bad",
    ["ab", "a" * 33, "_lead", "-lead", "has space", "has/slash", "has.dot", "한글", ""],
)
def test_rejects_usernames_that_would_break_the_id_contract(tmp_path, bad):
    """id가 경로·키의 축이 되므로 파일시스템 안전 문자만 받는다."""
    with pytest.raises(InvalidUsernameError):
        _store(tmp_path).create_owner(bad, "hunter2!!")


def test_username_is_stored_as_typed_but_id_is_normalized(tmp_path):
    u = _store(tmp_path).create_owner("Eunchong", "hunter2!!")
    assert u.username == "Eunchong"
    assert u.id == "eunchong"


def test_duplicate_username_is_rejected_case_insensitively(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    with pytest.raises(UsernameTakenError):
        s.create_member("OWNER", "hunter2!!")


# ── role 계약 ──


def test_first_account_is_owner_and_second_owner_is_rejected(tmp_path):
    s = _store(tmp_path)
    owner = s.create_owner("owner", "hunter2!!")
    assert owner.role == "owner"
    with pytest.raises(OwnerExistsError):
        s.create_owner("other", "hunter2!!")


def test_members_are_created_with_member_role(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    m = s.create_member("mate", "hunter2!!")
    assert m.role == "member"
    assert s.owner().id == "owner"


def test_owner_cannot_be_deleted(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    with pytest.raises(LastOwnerError):
        s.delete("owner")
    assert s.get("owner") is not None


def test_owner_cannot_be_disabled(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    with pytest.raises(LastOwnerError):
        s.set_disabled("owner", True)


def test_member_can_be_deleted_and_disabled(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    s.create_member("mate", "hunter2!!")
    s.set_disabled("mate", True)
    assert s.get("mate").disabled is True
    assert s.delete("mate") is True
    assert s.get("mate") is None


def test_member_cannot_be_created_before_owner(tmp_path):
    """부트스트랩 전에는 계정이 생기지 않는다 — 계정 탈취 경로 차단."""
    with pytest.raises(OwnerExistsError):
        _store(tmp_path).create_member("mate", "hunter2!!")


# ── 비밀번호 ──


def test_password_is_never_stored_in_plaintext(tmp_path):
    path = tmp_path / "users.json"
    UserStore(path).create_owner("owner", "sup3rsecret!")
    raw = path.read_text(encoding="utf-8")
    assert "sup3rsecret!" not in raw
    rec = json.loads(raw)["users"][0]
    assert set(rec) >= {"id", "username", "password_hash", "salt", "role", "created_at", "disabled"}
    assert "password" not in rec


def test_short_password_is_rejected(tmp_path):
    with pytest.raises(WeakPasswordError):
        _store(tmp_path).create_owner("owner", "short")


def test_authenticate_matches_by_id_case_insensitively(tmp_path):
    s = _store(tmp_path)
    s.create_owner("Eunchong", "hunter2!!")
    assert s.authenticate("eunchong", "hunter2!!").id == "eunchong"
    assert s.authenticate("EUNCHONG", "hunter2!!").id == "eunchong"
    assert s.authenticate("eunchong", "wrong") is None
    assert s.authenticate("nobody", "hunter2!!") is None


def test_disabled_user_cannot_authenticate(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    s.create_member("mate", "hunter2!!")
    s.set_disabled("mate", True)
    assert s.authenticate("mate", "hunter2!!") is None


def test_set_password_replaces_hash_and_salt(tmp_path):
    s = _store(tmp_path)
    before = s.create_owner("owner", "hunter2!!")
    s.set_password("owner", "newpass!!")
    after = s.get("owner")
    assert after.salt != before.salt
    assert s.authenticate("owner", "newpass!!") is not None
    assert s.authenticate("owner", "hunter2!!") is None


# ── 영속·손상 ──


def test_writes_atomically_and_leaves_no_tmp(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    assert [p.name for p in tmp_path.iterdir()] == ["users.json"]


def test_corrupt_file_locks_the_store_instead_of_emptying_it(tmp_path):
    """빈 저장소로 '회복'하면 아무나 부트스트랩해 소유자를 가져간다.

    SettingsStore의 손상 회복(빈 설정)과 의도적으로 다르다 — 설정은 잃어도
    기본값으로 굴러가지만, 사용자 목록이 비면 그게 곧 계정 탈취 경로다.
    """
    path = tmp_path / "users.json"
    path.write_text("{ this is not json", encoding="utf-8")
    s = UserStore(path)
    assert s.corrupt is True
    with pytest.raises(UserStoreCorruptError):
        s.create_owner("attacker", "hunter2!!")
    with pytest.raises(UserStoreCorruptError):
        s.authenticate("owner", "hunter2!!")


def test_missing_file_is_an_empty_store_awaiting_bootstrap(tmp_path):
    s = _store(tmp_path)
    assert s.corrupt is False
    assert s.owner() is None
    assert s.list() == []


def test_list_is_sorted_by_id_and_hides_secrets(tmp_path):
    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    s.create_member("alpha", "hunter2!!")
    listed = s.list()
    assert [u.id for u in listed] == ["alpha", "owner"]
    assert not hasattr(listed[0], "password_hash")


def test_login_timing_does_not_reveal_whether_a_user_exists(tmp_path):
    """응답 시간이 사용자 존재를 알려 주면 안 된다 (보안 리뷰 지적 1).

    고치기 전 실측은 존재 212ms / 부재 0.00ms(=56000배)였다. 메시지가 같아도
    시간이 완벽한 오라클이 된다. 여기선 "부재 경로도 scrypt를 한 번은 돈다"만
    확인한다 — CI 부하에 흔들리지 않도록 배수 임계는 넉넉히 잡는다.
    """
    import time

    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")

    def elapsed(username: str) -> float:
        best = float("inf")
        for _ in range(3):
            start = time.perf_counter()
            s.authenticate(username, "wrong-password")
            best = min(best, time.perf_counter() - start)
        return best

    existing = elapsed("owner")
    missing = elapsed("ghost")
    assert existing > 0
    # 부재 경로가 존재 경로의 1/5보다 빠르면 타이밍만으로 구분된다
    assert missing > existing / 5, f"존재={existing:.4f}s 부재={missing:.4f}s"


def test_disabled_user_also_pays_the_hash_cost(tmp_path):
    import time

    s = _store(tmp_path)
    s.create_owner("owner", "hunter2!!")
    s.create_member("mate", "hunter2!!")
    s.set_disabled("mate", True)

    start = time.perf_counter()
    assert s.authenticate("mate", "hunter2!!") is None
    assert time.perf_counter() - start > 0.005
