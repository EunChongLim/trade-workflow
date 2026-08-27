"""대화 동반 이동 — AI가 새로 만든 캔버스의 [열기]가 현재 대화를 함께 옮긴다.

증상(사용자 보고 2026-08-27): 캔버스 A에서 "워크플로우 작성해줘" → AI가 새
캔버스 생성 → [열기] 클릭 → 대화가 A 키에 묶여 있어 "사라진 것처럼" 보이고,
새 캔버스에서는 맥락 없는 빈 대화로 시작한다. 대화 디렉토리에 SDK resume
세션 파일이 함께 있으므로 **디렉토리 이동만으로 AI 기억까지 이어진다**.
"""
import asyncio
import json

from swing_trader.chat.session import ChatSessionManager

from .test_conversations import FakeAdapter, _drain, _events


def _send(mgr, text, workspace="draft"):
    asyncio.run(_drain(mgr.send(text, context={"workspace": workspace})))


def test_move_carries_messages_and_session(tmp_path):
    adapter = FakeAdapter([_events("만들었어요")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    _send(mgr, "워크플로우 작성해줘")
    cid = adapter.conversations[0]
    # 어댑터가 대화 디렉토리에 남기는 SDK resume 포인터 흉내 (prod 배선 동일 경로)
    session = tmp_path / "draft" / "conversations" / cid / "agent_session.json"
    session.write_text(json.dumps({"session_id": "s-1"}), encoding="utf-8")

    meta = asyncio.run(mgr.move_conversation("draft", "claude/new-flow", cid))

    assert meta["id"] == cid
    # 대상 캔버스: active + 히스토리 + 세션 파일까지 통째로
    assert mgr.list_conversations("claude/new-flow")["active"] == cid
    assert [e["text"] for e in mgr.history("claude/new-flow")] == [
        "워크플로우 작성해줘", "만들었어요"]
    assert meta["session_id"] == "s-1"
    # 원 캔버스: 목록에서 사라지고 active 해제
    assert mgr.list_conversations("draft")["conversations"] == []
    assert mgr.list_conversations("draft")["active"] is None


def test_move_unknown_conversation_raises(tmp_path):
    mgr = ChatSessionManager(FakeAdapter(), log_dir=tmp_path)
    try:
        asyncio.run(mgr.move_conversation("draft", "user/a", "nope"))
        raise AssertionError("ValueError가 나야 한다")
    except ValueError:
        pass


def test_move_same_workspace_is_activation_only(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    _send(mgr, "질문")
    cid = adapter.conversations[0]
    meta = asyncio.run(mgr.move_conversation("draft", "draft", cid))
    assert meta["id"] == cid
    assert mgr.list_conversations("draft")["active"] == cid


def test_move_nonactive_conversation_keeps_source_active(tmp_path):
    """active가 아닌 대화를 옮겨도 원 캔버스의 active 포인터는 유지된다."""
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    _send(mgr, "첫")
    first = adapter.conversations[0]
    mgr.create_conversation("draft")
    _send(mgr, "둘째")
    second = adapter.conversations[1]
    assert mgr.list_conversations("draft")["active"] == second

    asyncio.run(mgr.move_conversation("draft", "user/a", first))

    assert mgr.list_conversations("draft")["active"] == second
    assert mgr.list_conversations("user/a")["active"] == first
