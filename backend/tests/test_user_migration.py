"""전역 데이터 → 소유자 디렉토리 이관 (이슈 14 B항) — **유실 0건이 계약**.

이 파일이 먼저 못 박는 것은 "개수가 같은가"다. 이관은 파일을 옮기는 작업이라
조용히 한두 개를 흘려도 예외가 나지 않는다 — 그래서 이관 전후 개수를 세는
테스트를 구현보다 먼저 둔다.

실데이터 검증(사용자의 `backend/.cache/` 복사본)은 별도 스크립트가 아니라
`test_real_cache_shaped_layout_migrates_intact`가 같은 형태를 합성해 대신한다 —
CI에서 재현 가능해야 하기 때문이다. 실데이터 자체는 **복사본에서만** 만진다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from swing_trader.user_data import (
    MIGRATION_MARKER,
    MigrationError,
    count_conversations,
    count_json_files,
    count_jsonl_lines,
    migrate_global_to_owner,
)

OWNER = "testowner"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _workspace_json(namespace: str, name: str) -> str:
    return json.dumps(
        {
            "namespace": namespace,
            "name": name,
            "spec": {"nodes": [], "edges": []},
            "label": None,
            "description": None,
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    )


def _run_line(run_id: str, workspace: str | None) -> str:
    return json.dumps(
        {
            "at": "2026-01-01T00:00:00+00:00",
            "run_id": run_id,
            "workspace": workspace,
            "reference_time": None,
            "node_row_counts": {},
            "trade_summaries": [],
            "spec_nodes": [],
            "spec_edges": [],
        }
    )


def make_legacy_cache(root: Path, *, workspaces: int = 3, runs: int = 5, convs: int = 2) -> Path:
    """이관 전의 전역 `.cache/` 모양을 합성한다."""
    for i in range(workspaces):
        ns = "user" if i % 2 == 0 else "claude"
        _write(root / "workspaces" / ns / f"ws{i}.json", _workspace_json(ns, f"ws{i}"))
    _write(root / "workspaces" / "draft" / "draft.json", _workspace_json("draft", "draft"))

    _write(
        root / "run_history.jsonl",
        "".join(_run_line(f"r{i}", "user/ws0") + "\n" for i in range(runs)),
    )

    for i in range(convs):
        _write(
            root / "chat" / "user__ws0" / "conversations" / f"c{i}" / "messages.jsonl",
            json.dumps({"at": "2026-01-01T00:00:00+00:00", "role": "user", "text": "hi"}) + "\n",
        )
    _write(root / "chat" / "user__ws0" / "active.json", json.dumps({"conversation_id": "c0"}))
    # 소유자 Claude 자격 — **전역 자원**이라 이관 대상이 아니다 (PRD: 구독 공유).
    _write(root / "chat" / "oauth_token.json", json.dumps({"token": "sk-ant-oat-secret"}))

    _write(root / "workspace_snapshots" / "user" / "ws0" / "20260101T000000000000-000001.json",
           _workspace_json("user", "ws0"))

    _write(root / "settings.json", json.dumps({
        "max_inflight": 4,
        "chat_model": "claude-opus-4-5",
        "chat_turn_timeout_sec": 900,
        "active_autotrade_spec": {"nodes": []},
    }))
    return root


# ── 개수 계약 ───────────────────────────────────────────────────────────────


def test_counts_are_identical_before_and_after(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    before = (
        count_json_files(cache / "workspaces"),
        count_jsonl_lines(cache / "run_history.jsonl"),
        count_conversations(cache / "chat"),
        count_json_files(cache / "workspace_snapshots"),
    )
    assert before == (4, 5, 2, 1)  # draft 포함 4 — 합성 데이터의 자기 검증

    report = migrate_global_to_owner(cache, OWNER)
    assert report["migrated"] is True

    dest = cache / "users" / OWNER
    after = (
        count_json_files(dest / "workspaces"),
        count_jsonl_lines(dest / "run_history.jsonl"),
        count_conversations(dest / "chat"),
        count_json_files(dest / "workspace_snapshots"),
    )
    assert after == before


def test_originals_are_removed_only_after_success(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    migrate_global_to_owner(cache, OWNER)
    assert not (cache / "workspaces").exists()
    assert not (cache / "run_history.jsonl").exists()
    assert not (cache / "workspace_snapshots").exists()
    # chat/은 oauth_token.json 때문에 디렉토리 자체는 남는다 — 대화만 비워진다.
    assert not (cache / "chat" / "user__ws0").exists()


def test_owner_oauth_token_stays_global(tmp_path: Path):
    """Claude 자격은 소유자 구독 공유(PRD 명시 비목표) — 사용자 디렉토리로 옮기지 않는다."""
    cache = make_legacy_cache(tmp_path / ".cache")
    migrate_global_to_owner(cache, OWNER)
    assert (cache / "chat" / "oauth_token.json").exists()
    assert not (cache / "users" / OWNER / "chat" / "oauth_token.json").exists()


def test_workspace_contents_survive_verbatim(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    original = (cache / "workspaces" / "user" / "ws0.json").read_text(encoding="utf-8")
    migrate_global_to_owner(cache, OWNER)
    moved = cache / "users" / OWNER / "workspaces" / "user" / "ws0.json"
    assert moved.read_text(encoding="utf-8") == original


# ── 멱등 ───────────────────────────────────────────────────────────────────


def test_second_run_is_a_no_op(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    migrate_global_to_owner(cache, OWNER)
    dest = cache / "users" / OWNER
    snapshot = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*"))

    second = migrate_global_to_owner(cache, OWNER)
    assert second["migrated"] is False
    assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*")) == snapshot


def test_marker_is_written_with_the_counts(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    migrate_global_to_owner(cache, OWNER)
    marker = json.loads(
        (cache / "users" / OWNER / MIGRATION_MARKER).read_text(encoding="utf-8")
    )
    assert marker["counts"]["workspaces"] == 4
    assert marker["counts"]["runs"] == 5
    assert marker["counts"]["conversations"] == 2


def test_no_legacy_data_is_not_an_error(tmp_path: Path):
    cache = tmp_path / ".cache"
    cache.mkdir()
    report = migrate_global_to_owner(cache, OWNER)
    assert report["migrated"] is True  # 마커만 남기고 끝 — 다음 기동에서 재시도 안 함
    assert (cache / "users" / OWNER / MIGRATION_MARKER).exists()


def test_existing_destination_is_not_overwritten(tmp_path: Path):
    """이미 소유자 데이터가 있으면 그 항목은 건드리지 않는다(덮어쓰기 = 유실)."""
    cache = make_legacy_cache(tmp_path / ".cache")
    dest = cache / "users" / OWNER
    _write(dest / "workspaces" / "user" / "mine.json", _workspace_json("user", "mine"))

    migrate_global_to_owner(cache, OWNER)
    assert (dest / "workspaces" / "user" / "mine.json").exists()
    # 목적지가 이미 있었으므로 원본은 남는다 — 조용한 유실 대신 눈에 보이는 잔존.
    assert (cache / "workspaces" / "user" / "ws0.json").exists()
    assert not (dest / "workspaces" / "user" / "ws0.json").exists()


# ── 설정 분리 ──────────────────────────────────────────────────────────────


def test_personal_settings_move_and_global_settings_stay(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    migrate_global_to_owner(cache, OWNER)

    personal = json.loads(
        (cache / "users" / OWNER / "settings.json").read_text(encoding="utf-8")
    )
    assert personal == {"chat_model": "claude-opus-4-5", "chat_turn_timeout_sec": 900}

    glob = json.loads((cache / "settings.json").read_text(encoding="utf-8"))
    assert glob["max_inflight"] == 4  # 공유 자원 정책 — 전역에 남는다
    assert glob["active_autotrade_spec"] == {"nodes": []}  # 거래 평면 — 이슈 15
    assert "chat_model" not in glob  # 진실이 두 곳에 있으면 안 된다


# ── 발굴 DB ────────────────────────────────────────────────────────────────


def test_discovery_db_is_copied_not_moved(tmp_path: Path):
    """`swing-trader.db` 한 파일에 발굴 테이블(개인)과 원장(소유자 전용)이 함께 있다.

    파일을 옮기면 이슈 15가 담당하는 원장이 사라진다 — 그래서 **복사**한다.
    유실 0건 계약은 지켜지고(양쪽에 다 있다), 스키마 분리는 이슈 15의 몫이다.
    """
    cache = make_legacy_cache(tmp_path / ".cache")
    (cache / "swing-trader.db").write_bytes(b"SQLite format 3\x00fake")
    migrate_global_to_owner(cache, OWNER)
    assert (cache / "swing-trader.db").exists()
    assert (cache / "users" / OWNER / "swing-trader.db").read_bytes() == (
        cache / "swing-trader.db"
    ).read_bytes()


# ── 실패 시 원본 보존 ──────────────────────────────────────────────────────


def test_count_mismatch_raises_and_keeps_the_original(tmp_path: Path, monkeypatch):
    cache = make_legacy_cache(tmp_path / ".cache")

    real = count_json_files

    def lying_count(path: Path) -> int:
        # 목적지를 셀 때만 한 개 모자라게 답한다 → 검증 실패를 강제
        n = real(path)
        return n - 1 if "users" in path.parts else n

    monkeypatch.setattr("swing_trader.user_data.count_json_files", lying_count)

    with pytest.raises(MigrationError):
        migrate_global_to_owner(cache, OWNER)
    assert (cache / "workspaces" / "user" / "ws0.json").exists()
    assert not (cache / "users" / OWNER / MIGRATION_MARKER).exists()


def test_rejects_unsafe_user_id(tmp_path: Path):
    cache = make_legacy_cache(tmp_path / ".cache")
    for bad in ("../escape", "a/b", "", "C:evil"):
        with pytest.raises(ValueError):
            migrate_global_to_owner(cache, bad)
