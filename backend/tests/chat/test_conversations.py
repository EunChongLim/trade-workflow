"""대화 다중화 — 목록/새대화/선택/삭제/재개 (.scratch/ai-panel-conversations/01).

FakeAdapter는 conversation-aware Protocol(send(text, *, workspace, conversation))을
구현한다 — 세션ID 기반 재개는 어댑터가 대화 키로 세션 파일을 가르는 것이 실체.
"""
import asyncio

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager


class FakeAdapter:
    def __init__(self, scripts: list[list[ChatEvent]] | None = None):
        self._scripts = scripts or []
        self.received: list[str] = []
        self.workspaces: list[str] = []
        self.conversations: list[str] = []
        self.reset_calls: list[tuple[str, str | None]] = []

    async def send(self, text: str, *, workspace: str, conversation: str):
        self.received.append(text)
        self.workspaces.append(workspace)
        self.conversations.append(conversation)
        script = self._scripts.pop(0) if self._scripts else [ChatEvent(type="done")]
        for ev in script:
            yield ev

    async def reset(self, workspace: str, conversation: str | None = None) -> None:
        self.reset_calls.append((workspace, conversation))


def _events(*texts: str) -> list[ChatEvent]:
    evs = [ChatEvent(type="assistant_text", text=t) for t in texts]
    evs.append(ChatEvent(type="done"))
    return evs


async def _drain(agen):
    return [e async for e in agen]


# ── 트레이서 불릿: send가 대화를 만들고 그 대화로 히스토리가 읽힌다 ──────────

def test_send_creates_active_conversation(tmp_path):
    adapter = FakeAdapter([_events("응답")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("안녕")))
    assert len(adapter.conversations) == 1
    cid = adapter.conversations[0]
    listing = mgr.list_conversations("draft")
    assert listing["active"] == cid
    assert [c["id"] for c in listing["conversations"]] == [cid]
    # 기본 history = active 대화
    assert [e["text"] for e in mgr.history("draft")] == ["안녕", "응답"]
    # conversation_id 명시 조회도 동일
    assert [e["text"] for e in mgr.history("draft", conversation_id=cid)] == ["안녕", "응답"]


# ── 새대화: 이전 대화는 목록에 남고, 새 대화는 빈 히스토리로 active ─────────

def test_create_conversation_keeps_previous_in_list(tmp_path):
    adapter = FakeAdapter([_events("첫 응답"), _events("새 응답")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("첫 질문")))
    old_cid = adapter.conversations[0]

    meta = mgr.create_conversation("draft")
    new_cid = meta["id"]
    assert new_cid != old_cid
    listing = mgr.list_conversations("draft")
    assert listing["active"] == new_cid
    assert {c["id"] for c in listing["conversations"]} == {old_cid, new_cid}
    assert mgr.history("draft") == []  # 새 대화는 빈 히스토리

    # 다음 send는 새 대화로 흐른다 (어댑터가 새 conv id 수신 = 새 SDK 세션)
    asyncio.run(_drain(mgr.send("새 질문")))
    assert adapter.conversations[-1] == new_cid
    # 이전 대화 히스토리는 그대로
    assert [e["text"] for e in mgr.history("draft", conversation_id=old_cid)] == [
        "첫 질문", "첫 응답"]


# ── 이전 대화 재개: select → 다음 send가 그 대화(=그 세션)로 ────────────────

def test_select_conversation_resumes_previous(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b"), _events("c")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("첫 대화")))
    first = adapter.conversations[0]
    mgr.create_conversation("draft")
    asyncio.run(_drain(mgr.send("둘째 대화")))

    mgr.select_conversation("draft", first)
    assert mgr.list_conversations("draft")["active"] == first
    assert [e["text"] for e in mgr.history("draft")] == ["첫 대화", "a"]
    asyncio.run(_drain(mgr.send("이어서")))
    assert adapter.conversations[-1] == first  # 어댑터가 첫 대화 키로 재개
    assert [e["text"] for e in mgr.history("draft", conversation_id=first)] == [
        "첫 대화", "a", "이어서", "c"]


def test_select_unknown_conversation_raises(tmp_path):
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    try:
        mgr.select_conversation("draft", "c-none")
        raise AssertionError("존재하지 않는 대화 선택이 통과했다")
    except ValueError as e:
        assert "찾을 수 없다" in str(e)


# ── send가 context.conversation 명시 대화로 흐른다 ──────────────────────────

def test_send_with_explicit_conversation(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("첫")))
    first = adapter.conversations[0]
    mgr.create_conversation("draft")  # active는 새 대화로 이동

    out = asyncio.run(_drain(mgr.send("명시", context={"conversation": first})))
    assert out[-1].type == "done"
    assert adapter.conversations[-1] == first
    # 명시 send가 그 대화를 active로 승격
    assert mgr.list_conversations("draft")["active"] == first


def test_send_with_unknown_conversation_yields_error(tmp_path):
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi", context={"conversation": "cNOPE"})))
    assert out[-1].type == "error" and "찾을 수 없다" in out[-1].message


def test_send_with_malformed_conversation_id_yields_error(tmp_path):
    """path traversal 가드 — 이물 id는 파일 접근 전에 거부."""
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi", context={"conversation": "../evil"})))
    assert out[-1].type == "error" and "형식" in out[-1].message
    assert list(tmp_path.iterdir()) == []  # 부작용 0


# ── 삭제: archive 이동 + active 해제 + 어댑터 세션 정리 ─────────────────────

def test_delete_conversation_archives_and_clears_active(tmp_path):
    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    cid = adapter.conversations[0]
    asyncio.run(mgr.delete_conversation("draft", cid))
    listing = mgr.list_conversations("draft")
    assert listing["active"] is None and listing["conversations"] == []
    assert adapter.reset_calls == [("draft", cid)]
    archived = list((tmp_path / "draft" / "archive").iterdir())
    assert len(archived) == 1 and archived[0].name.startswith(cid)


def test_delete_unknown_conversation_raises(tmp_path):
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    try:
        asyncio.run(mgr.delete_conversation("draft", "cNOPE"))
        raise AssertionError("존재하지 않는 대화 삭제가 통과했다")
    except ValueError:
        pass


def test_delete_clears_stale_active_pointer_file(tmp_path):
    """active 해제는 move 전에 판정 — 이동 후 존재 검사로는 항상 불발(리뷰 확정)."""
    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    cid = adapter.conversations[0]
    asyncio.run(mgr.delete_conversation("draft", cid))
    # 포인터 파일 자체가 제거돼야 한다 (스테일 잔존 금지)
    assert not (tmp_path / "draft" / "active.json").exists()


def test_delete_move_failure_preserves_session_and_raises_oserror(tmp_path, monkeypatch):
    """move 실패(Windows 파일 잠금) 시: OSError 전파 + 대화·세션·active 전부 불변.

    리뷰 확정 결함 — 기존 구현은 adapter.reset(세션 삭제)이 move보다 먼저라
    실패 시 resume 컨텍스트만 조용히 소실됐다.
    """
    import shutil as _shutil

    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    cid = adapter.conversations[0]
    # 어댑터 세션 파일 시뮬레이션 (prod: log_dir == state_dir)
    session_file = tmp_path / "draft" / "conversations" / cid / "agent_session.json"
    session_file.write_text('{"session_id": "sid-1"}', encoding="utf-8")

    def boom(*a, **k):
        raise PermissionError("파일이 사용 중입니다")

    monkeypatch.setattr(_shutil, "move", boom)
    try:
        asyncio.run(mgr.delete_conversation("draft", cid))
        raise AssertionError("move 실패가 삼켜졌다")
    except OSError:
        pass
    # 상태 불변: 대화 목록에 남고, active 유지, 어댑터 reset 미호출(세션 보존)
    listing = mgr.list_conversations("draft")
    assert [c["id"] for c in listing["conversations"]] == [cid]
    assert listing["active"] == cid
    assert adapter.reset_calls == []
    assert session_file.exists()


# ── 마이그레이션: 단일 스레드 → 첫 대화 승격 (세션 연속성 보존) ─────────────

def test_migrates_single_thread_to_first_conversation(tmp_path):
    key_dir = tmp_path / "user__mine"
    key_dir.mkdir(parents=True)
    (key_dir / "messages.jsonl").write_text(
        '{"at":"2026-07-01T00:00:00+00:00","role":"user","text":"옛 질문"}\n'
        '{"at":"2026-07-01T00:00:01+00:00","role":"assistant","text":"옛 응답"}\n',
        encoding="utf-8",
    )
    (key_dir / "agent_session.json").write_text(
        '{"session_id": "sid-legacy"}', encoding="utf-8"
    )
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    listing = mgr.list_conversations("user/mine")
    assert len(listing["conversations"]) == 1
    meta = listing["conversations"][0]
    assert listing["active"] == meta["id"]
    assert meta["title"] == "옛 질문"
    assert meta["session_id"] == "sid-legacy"  # SDK resume 연속성
    assert not (key_dir / "messages.jsonl").exists()
    assert [e["text"] for e in mgr.history("user/mine")] == ["옛 질문", "옛 응답"]


# ── 캔버스 간 격리 + 목록 메타 ───────────────────────────────────────────────

def test_conversations_isolated_per_workspace(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("A질문", context={"workspace": "user/a"})))
    asyncio.run(_drain(mgr.send("B질문", context={"workspace": "user/b"})))
    la = mgr.list_conversations("user/a")
    lb = mgr.list_conversations("user/b")
    assert len(la["conversations"]) == 1 and len(lb["conversations"]) == 1
    assert la["conversations"][0]["id"] != lb["conversations"][0]["id"]
    assert la["conversations"][0]["title"] == "A질문"
    assert la["conversations"][0]["message_count"] == 2


def test_list_conversations_sorted_by_updated_desc(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b"), _events("c")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("첫")))
    first = adapter.conversations[0]
    mgr.create_conversation("draft")
    asyncio.run(_drain(mgr.send("둘")))
    second = adapter.conversations[-1]
    # 첫 대화에 다시 send → updated_at 최신 = 목록 맨 앞
    asyncio.run(_drain(mgr.send("갱신", context={"conversation": first})))
    ids = [c["id"] for c in mgr.list_conversations("draft")["conversations"]]
    assert ids == [first, second]
