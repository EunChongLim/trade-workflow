"""SessionStore — 서버측 세션 (이슈 13 C항).

파일 영속을 고른 근거는 sessions.py 모듈 docstring 참조. 여기선 계약만 고정한다.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from swing_trader.accounts.sessions import SessionStore


def _store(tmp_path, **kw) -> SessionStore:
    return SessionStore(tmp_path / "sessions.json", **kw)


def test_issue_then_resolve_round_trips(tmp_path):
    s = _store(tmp_path)
    token = s.issue("eunchong")
    rec = s.resolve(token)
    assert rec is not None and rec.user_id == "eunchong"


def test_token_is_long_and_unguessable(tmp_path):
    s = _store(tmp_path)
    a, b = s.issue("u"), s.issue("u")
    assert a != b
    assert len(a) >= 32


def test_raw_token_is_not_written_to_disk(tmp_path):
    """파일이 새도 세션을 재생할 수 없게 — 저장은 토큰의 sha256만."""
    path = tmp_path / "sessions.json"
    token = SessionStore(path).issue("eunchong")
    raw = path.read_text(encoding="utf-8")
    assert token not in raw
    rec = json.loads(raw)["sessions"][0]
    assert set(rec) == {"token_hash", "user_id", "created_at", "expires_at"}


def test_sessions_survive_process_restart(tmp_path):
    """--reload 개발 루프에서 매 저장마다 로그아웃되지 않아야 한다."""
    path = tmp_path / "sessions.json"
    token = SessionStore(path).issue("eunchong")
    assert SessionStore(path).resolve(token) is not None


def test_unknown_token_resolves_to_none(tmp_path):
    assert _store(tmp_path).resolve("nope") is None
    assert _store(tmp_path).resolve("") is None
    assert _store(tmp_path).resolve(None) is None


def test_expired_session_is_rejected_and_pruned(tmp_path):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    clock = {"t": now}
    s = _store(tmp_path, ttl=timedelta(days=30), now_fn=lambda: clock["t"])
    token = s.issue("eunchong")
    clock["t"] = now + timedelta(days=31)
    assert s.resolve(token) is None
    assert json.loads((tmp_path / "sessions.json").read_text())["sessions"] == []


def test_revoke_invalidates_server_side(tmp_path):
    s = _store(tmp_path)
    token = s.issue("eunchong")
    assert s.revoke(token) is True
    assert s.resolve(token) is None
    assert s.revoke(token) is False


def test_revoke_user_kills_every_session_of_that_user(tmp_path):
    s = _store(tmp_path)
    a, b = s.issue("mate"), s.issue("mate")
    keep = s.issue("owner")
    assert s.revoke_user("mate") == 2
    assert s.resolve(a) is None and s.resolve(b) is None
    assert s.resolve(keep) is not None


def test_corrupt_file_recovers_as_empty(tmp_path):
    """users.json과 달리 세션은 비워도 안전하다 — 최악이 재로그인."""
    path = tmp_path / "sessions.json"
    path.write_text("not json at all", encoding="utf-8")
    s = SessionStore(path)
    token = s.issue("eunchong")
    assert s.resolve(token) is not None


def test_writes_atomically_and_leaves_no_tmp(tmp_path):
    _store(tmp_path).issue("eunchong")
    assert [p.name for p in tmp_path.iterdir()] == ["sessions.json"]


def test_ttl_is_configurable(tmp_path):
    s = _store(tmp_path, ttl=timedelta(hours=1))
    rec = s.resolve(s.issue("u"))
    assert (rec.expires_at - rec.created_at) == timedelta(hours=1)
