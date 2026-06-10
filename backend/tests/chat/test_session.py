"""ChatSessionManager — 직렬화·로그 영속·어댑터 중계 (fake 어댑터 격리, ADR 0009 패턴)."""
import asyncio

from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager


class FakeAdapter:
    def __init__(self, scripts: list[list[ChatEvent]]):
        self._scripts = scripts
        self.received: list[str] = []
        self.reset_count = 0

    async def send(self, text: str):
        self.received.append(text)
        for ev in self._scripts.pop(0):
            yield ev

    async def reset(self) -> None:
        self.reset_count += 1


def _events(*texts: str) -> list[ChatEvent]:
    evs = [ChatEvent(type="assistant_text", text=t) for t in texts]
    evs.append(ChatEvent(type="done"))
    return evs


async def _drain(agen):
    return [e async for e in agen]


def test_send_relays_events_and_persists_log(tmp_path):
    adapter = FakeAdapter([_events("안녕하세요")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("골든크로스 매매법 만들어줘")))
    assert [e.type for e in out] == ["assistant_text", "done"]
    hist = mgr.history()
    assert hist[0]["role"] == "user" and "골든크로스" in hist[0]["text"]
    assert hist[1]["role"] == "assistant" and hist[1]["text"] == "안녕하세요"
    # 영속 확인 — 새 매니저가 같은 로그를 읽는다
    mgr2 = ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    assert len(mgr2.history()) == 2


def test_context_is_prefixed_to_user_text(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("결과 어때?", context={"workspace": "user/mine"})))
    assert adapter.received[0].startswith("[현재 캔버스: user/mine]")
    assert mgr.history()[0]["text"] == "결과 어때?"  # 로그엔 원문만


def test_action_events_are_logged_with_assistant_turn(tmp_path):
    evs = [ChatEvent(type="assistant_text", text="만들었어요"),
           ChatEvent(type="action", action={"kind": "workspace_written", "namespace": "claude",
                                            "name": "idea1", "created": True,
                                            "snapshot_saved": False}),
           ChatEvent(type="done")]
    mgr = ChatSessionManager(FakeAdapter([evs]), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("만들어줘")))
    assert mgr.history()[1]["actions"][0]["name"] == "idea1"


def test_adapter_exception_yields_error_event(tmp_path):
    class Boom:
        async def send(self, text):
            raise RuntimeError("claude 죽음")
            yield  # pragma: no cover — async generator로 만들기 위한 표식
        async def reset(self): ...
    mgr = ChatSessionManager(Boom(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert out[-1].type == "error" and "claude 죽음" in out[-1].message


def test_reset_archives_log_and_resets_adapter(tmp_path):
    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    asyncio.run(mgr.reset())
    assert adapter.reset_count == 1 and mgr.history() == []
    assert len(list((tmp_path / "archive").glob("*.jsonl"))) == 1


def test_abandoned_stream_releases_lock(tmp_path):
    """소비자가 스트림을 중간에 버려도(WS 끊김) 다음 send가 가능해야 한다."""
    adapter = FakeAdapter([_events("a", "b", "c"), _events("d")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)

    async def scenario():
        agen = mgr.send("first")
        await agen.__anext__()           # 일부만 소비
        await agen.aclose()              # WS 끊김 시뮬레이션
        return await _drain(mgr.send("second"))  # lock이 풀려 있어야 진행

    out = asyncio.run(asyncio.wait_for(scenario(), timeout=5))
    assert out[-1].type == "done"


def test_reset_during_streaming_no_orphan_entries(tmp_path):
    """스트리밍 중 reset은 진행 중 턴이 끝날 때까지 대기하고 고아 엔트리를 안 만든다.

    시나리오: send agen 시작 → __anext__ 1회 → reset_task 생성 → sleep 양보 수회로
    reset이 lock 대기 중임 확인 → aclose()로 턴 종료 → reset 완료 → history == []
    """
    adapter = FakeAdapter([_events("a", "b", "c")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)

    async def scenario():
        agen = mgr.send("x")
        await agen.__anext__()  # 첫 이벤트 소비 — 스트리밍 진행 중(lock 보유)
        reset_task = asyncio.create_task(mgr.reset())
        # reset_task가 lock 대기 중임을 확인 (아직 완료 안 됨)
        for _ in range(5):
            await asyncio.sleep(0)
        assert not reset_task.done(), "reset이 lock 대기 없이 즉시 완료되었다 — lock 직렬화 깨짐"
        # 턴 종료
        await agen.aclose()
        await reset_task
        return mgr.history()

    hist = asyncio.run(asyncio.wait_for(scenario(), timeout=5))
    assert hist == [], f"reset 후 고아 엔트리 존재: {hist}"


def test_history_skips_corrupt_lines(tmp_path):
    """손상된 JSONL 라인은 건너뛰고 정상 라인만 반환한다."""
    mgr = ChatSessionManager(FakeAdapter([_events("ok")]), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hi")))
    # 로그 파일에 손상 라인 삽입
    log_path = tmp_path / "messages.jsonl"
    good_lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    corrupted = good_lines[:1] + ["INVALID_JSON{{{{"] + good_lines[1:]
    log_path.write_text("\n".join(corrupted) + "\n", encoding="utf-8")
    hist = mgr.history()
    # 손상 라인은 skip, 정상 라인만 반환
    assert all(isinstance(e, dict) for e in hist)
    assert len(hist) == len(good_lines)  # 손상 라인 제외한 개수
