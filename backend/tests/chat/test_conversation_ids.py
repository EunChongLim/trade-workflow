"""대화·스냅샷 식별자 고유성 — 시계 해상도 충돌 회귀
(.scratch/product-benchmark/issues/10).

Windows 시계는 ``datetime.now()``가 연속 호출에서 **같은 값**을 내는 해상도라
(이 저장소 실측: 8회 연속 호출이 전부 동일) 타임스탬프만으로 만든 id는 같은 틱에서
충돌했다 = 서로 다른 대화가 같은 디렉토리를 공유해 히스토리가 섞였다.

여기서는 **시계를 고정(freeze)해도** ① id 고유성 ② 사전식 정렬 = 시간순
③ 옛 형식 id 하위호환이 유지되는지를 못 박는다.
"""
import asyncio
from datetime import datetime, timezone

from swing_trader.chat import clock
from swing_trader.chat.session import ChatSessionManager
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.wskey import NAME_PATTERN
from swing_trader.nodes.pipeline import PipelineSpec
from swing_trader.workspaces import WorkspaceStore

FROZEN = datetime(2026, 8, 17, 12, 35, 33, 58739, tzinfo=timezone.utc)


def _frozen_clock() -> clock.MonotonicClock:
    """벽시계가 1µs도 전진하지 않는 최악 조건."""
    return clock.MonotonicClock(wall=lambda: FROZEN)


def _freeze(monkeypatch) -> None:
    """프로세스 기본 시계를 고정 벽시계로 교체 — 매니저/스냅샷 경로까지 덮는다."""
    monkeypatch.setattr(clock, "_CLOCK", _frozen_clock())


# ── 시계 자체 ────────────────────────────────────────────────────────────────

def test_monotonic_clock_strictly_increases_under_frozen_wall():
    c = _frozen_clock()
    ts = [c.now() for _ in range(1000)]
    assert len(set(ts)) == 1000
    assert ts == sorted(ts)


def test_monotonic_stamp_unique_and_sortable_under_frozen_wall():
    c = _frozen_clock()
    stamps = [c.stamp() for _ in range(1000)]
    assert len(set(stamps)) == 1000
    assert stamps == sorted(stamps)  # 사전식 정렬 = 시간순 (고정폭 %f)


# ── 대화 id ──────────────────────────────────────────────────────────────────

def test_new_conversation_ids_unique_in_bulk():
    """실 시계로 연속 1000개 — 해상도 충돌이 그대로 드러나는 경로."""
    ids = [ChatSessionManager._new_conversation_id() for _ in range(1000)]
    assert len(set(ids)) == 1000


def test_new_conversation_ids_unique_and_sorted_under_frozen_clock(monkeypatch):
    _freeze(monkeypatch)
    ids = [ChatSessionManager._new_conversation_id() for _ in range(1000)]
    assert len(set(ids)) == 1000
    assert ids == sorted(ids)  # 시간순 정렬 가능성 유지 (목록 정렬이 의존)


def test_new_conversation_id_is_path_safe():
    """디렉토리명 = id — NAME_PATTERN(path traversal 가드)을 통과해야 한다."""
    for _ in range(50):
        assert NAME_PATTERN.fullmatch(ChatSessionManager._new_conversation_id())


# ── 매니저 경로: 같은 틱에 만든 대화들이 섞이지 않는다 ───────────────────────

def test_conversations_created_in_same_tick_stay_separate(tmp_path, monkeypatch):
    _freeze(monkeypatch)
    mgr = ChatSessionManager(_FakeAdapter(), log_dir=tmp_path)
    ids = [mgr.create_conversation("draft")["id"] for _ in range(20)]
    assert len(set(ids)) == 20
    listing = mgr.list_conversations("draft")
    assert {c["id"] for c in listing["conversations"]} == set(ids)
    assert listing["active"] == ids[-1]


def test_message_timestamps_strictly_increase_under_frozen_clock(tmp_path, monkeypatch):
    """``at``은 목록 정렬 키(updated_at) — 같은 틱이면 최근 대화 순서가 뒤집힌다."""
    _freeze(monkeypatch)
    mgr = ChatSessionManager(_FakeAdapter(), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("첫")))
    first = mgr.list_conversations("draft")["conversations"][0]["id"]
    mgr.create_conversation("draft")
    asyncio.run(_drain(mgr.send("둘")))
    asyncio.run(_drain(mgr.send("갱신", context={"conversation": first})))
    ats = [e["at"] for e in mgr.history("draft", conversation_id=first)]
    assert ats == sorted(ats) and len(set(ats)) == len(ats)
    assert mgr.list_conversations("draft")["conversations"][0]["id"] == first


# ── 하위호환: 옛 형식(랜덤 접미 없는) id를 계속 읽는다 ───────────────────────

def test_legacy_format_conversation_id_still_readable(tmp_path):
    legacy = "c20260817T123533058739"  # 수리 이전에 저장된 대화
    conv = tmp_path / "draft" / "conversations" / legacy
    conv.mkdir(parents=True)
    (conv / "messages.jsonl").write_text(
        '{"at":"2026-08-17T12:35:33.058739+00:00","role":"user","text":"옛 질문"}\n',
        encoding="utf-8",
    )
    mgr = ChatSessionManager(_FakeAdapter(), log_dir=tmp_path)
    assert [c["id"] for c in mgr.list_conversations("draft")["conversations"]] == [legacy]
    assert mgr.select_conversation("draft", legacy)["title"] == "옛 질문"
    assert [e["text"] for e in mgr.history("draft")] == ["옛 질문"]
    # 새 대화를 섞어도 옛 id가 그대로 목록에 남는다
    new_id = mgr.create_conversation("draft")["id"]
    assert {c["id"] for c in mgr.list_conversations("draft")["conversations"]} == {
        legacy, new_id}


# ── 스냅샷 파일명 (snapshots.py seq 가드 회귀) ───────────────────────────────

def test_snapshot_filenames_unique_under_frozen_clock(tmp_path, monkeypatch):
    _freeze(monkeypatch)
    ws = WorkspaceStore(tmp_path / "workspaces")
    snaps = WorkspaceSnapshotStore(tmp_path / "snapshots", keep=0)  # 0 = 정리 없음
    ws.put("user", "w1", spec=PipelineSpec.model_validate(
        {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []}))
    paths = [snaps.save(ws.get("user", "w1")) for _ in range(100)]
    assert len({p.name for p in paths}) == 100
    assert snaps.count("user", "w1") == 100
    # 파일명 사전식 정렬 = 저장 순서 (restore가 '최신 = 마지막'에 의존)
    assert [p.name for p in paths] == sorted(p.name for p in paths)


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────

class _FakeAdapter:
    async def send(self, text: str, *, workspace: str, conversation: str):
        from swing_trader.chat.events import ChatEvent

        yield ChatEvent(type="assistant_text", text="ok")
        yield ChatEvent(type="done")

    async def reset(self, workspace: str, conversation: str | None = None) -> None:
        return None


async def _drain(agen):
    return [e async for e in agen]
