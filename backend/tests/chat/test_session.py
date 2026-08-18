"""ChatSessionManager — 캔버스별 스레드·직렬화·로그 영속·어댑터 중계 (fake 격리, ADR 0009 패턴)."""
import asyncio

from swing_trader.chat.auth import AUTH_ERROR_CODE
from swing_trader.chat.events import ChatEvent
from swing_trader.chat.session import ChatSessionManager


class FakeAdapter:
    def __init__(self, scripts: list[list[ChatEvent]]):
        self._scripts = scripts
        self.received: list[str] = []
        self.workspaces: list[str] = []
        self.reset_keys: list[str] = []

    async def send(self, text: str, *, workspace: str, conversation: str):
        self.received.append(text)
        self.workspaces.append(workspace)
        for ev in self._scripts.pop(0):
            yield ev

    async def reset(self, workspace: str, conversation: str | None = None) -> None:
        self.reset_keys.append(workspace)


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
    hist = mgr.history("draft")
    assert hist[0]["role"] == "user" and "골든크로스" in hist[0]["text"]
    assert hist[1]["role"] == "assistant" and hist[1]["text"] == "안녕하세요"
    # 영속 확인 — 새 매니저가 같은 로그를 읽는다
    mgr2 = ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    assert len(mgr2.history("draft")) == 2


def test_context_is_prefixed_to_user_text(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("결과 어때?", context={"workspace": "user/mine"})))
    assert adapter.received[0].startswith("[현재 캔버스: user/mine]")
    assert adapter.workspaces == ["user/mine"]
    assert mgr.history("user/mine")[0]["text"] == "결과 어때?"  # 로그엔 원문만


def test_action_events_are_logged_with_assistant_turn(tmp_path):
    evs = [ChatEvent(type="assistant_text", text="만들었어요"),
           ChatEvent(type="action", action={"kind": "workspace_written", "namespace": "claude",
                                            "name": "idea1", "created": True,
                                            "snapshot_saved": False}),
           ChatEvent(type="done")]
    mgr = ChatSessionManager(FakeAdapter([evs]), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("만들어줘")))
    assert mgr.history("draft")[1]["actions"][0]["name"] == "idea1"


def test_adapter_exception_yields_error_event(tmp_path):
    class Boom:
        async def send(self, text, *, workspace, conversation):
            raise RuntimeError("claude 죽음")
            yield  # pragma: no cover — async generator로 만들기 위한 표식
        async def reset(self, workspace, conversation=None): ...
    mgr = ChatSessionManager(Boom(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert out[-1].type == "error" and "claude 죽음" in out[-1].message


def test_reset_archives_log_and_resets_adapter(tmp_path):
    adapter = FakeAdapter([_events("a")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x")))
    asyncio.run(mgr.reset("draft"))
    assert adapter.reset_keys == ["draft"] and mgr.history("draft") == []
    # 대화 다중화 후 아카이브 단위 = 대화 디렉토리
    assert len(list((tmp_path / "draft" / "archive").glob("*/messages.jsonl"))) == 1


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
        reset_task = asyncio.create_task(mgr.reset("draft"))
        # reset_task가 lock 대기 중임을 확인 (아직 완료 안 됨)
        for _ in range(5):
            await asyncio.sleep(0)
        assert not reset_task.done(), "reset이 lock 대기 없이 즉시 완료되었다 — lock 직렬화 깨짐"
        # 턴 종료
        await agen.aclose()
        await reset_task
        return mgr.history("draft")

    hist = asyncio.run(asyncio.wait_for(scenario(), timeout=5))
    assert hist == [], f"reset 후 고아 엔트리 존재: {hist}"


def test_history_skips_corrupt_lines(tmp_path):
    """손상된 JSONL 라인은 건너뛰고 정상 라인만 반환한다."""
    mgr = ChatSessionManager(FakeAdapter([_events("ok")]), log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hi")))
    # 로그 파일에 손상 라인 삽입 (대화 다중화 후 경로: conversations/{cid}/)
    [log_path] = (tmp_path / "draft" / "conversations").glob("*/messages.jsonl")
    good_lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    corrupted = good_lines[:1] + ["INVALID_JSON{{{{"] + good_lines[1:]
    log_path.write_text("\n".join(corrupted) + "\n", encoding="utf-8")
    hist = mgr.history("draft")
    # 손상 라인은 skip, 정상 라인만 반환
    assert all(isinstance(e, dict) for e in hist)
    assert len(hist) == len(good_lines)  # 손상 라인 제외한 개수


# --- 캔버스별 스레드 (스펙 2026-06-12 §2) ---

def test_threads_are_isolated_per_workspace(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hi-a", context={"workspace": "user/a"})))
    asyncio.run(_drain(mgr.send("hi-b", context={"workspace": "user/b"})))
    assert [e["text"] for e in mgr.history("user/a")] == ["hi-a", "a"]
    assert [e["text"] for e in mgr.history("user/b")] == ["hi-b", "b"]
    assert adapter.workspaces == ["user/a", "user/b"]


def test_missing_workspace_defaults_to_draft(tmp_path):
    adapter = FakeAdapter([_events("ok")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("hello")))  # context 없음
    assert adapter.workspaces == ["draft"]
    assert len(mgr.history("draft")) == 2


def test_invalid_workspace_yields_error_event(tmp_path):
    mgr = ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi", context={"workspace": "etc/../x"})))
    assert out[-1].type == "error"
    assert "캔버스 키" in out[-1].message      # 검증 출처 핀 (어댑터 IndexError가 아니라)
    assert list(tmp_path.iterdir()) == []      # 디렉토리·로그 미생성 핀 (부작용 0)


def test_reset_scopes_to_one_workspace(tmp_path):
    adapter = FakeAdapter([_events("a"), _events("b")])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    asyncio.run(_drain(mgr.send("x", context={"workspace": "user/a"})))
    asyncio.run(_drain(mgr.send("y", context={"workspace": "user/b"})))
    asyncio.run(mgr.reset("user/a"))
    assert mgr.history("user/a") == []
    assert len(mgr.history("user/b")) == 2
    assert adapter.reset_keys == ["user/a"]


def test_legacy_root_log_is_archived_on_init(tmp_path):
    (tmp_path / "messages.jsonl").write_text('{"role":"user","text":"old"}\n', encoding="utf-8")
    ChatSessionManager(FakeAdapter([]), log_dir=tmp_path)
    assert not (tmp_path / "messages.jsonl").exists()
    assert len(list((tmp_path / "archive").glob("legacy-*.jsonl"))) == 1


# ── 인증 실패 분류 (이슈 12 C) — 프론트가 문자열을 파싱하지 않게 코드를 싣는다 ──

def test_auth_failure_in_assistant_text_yields_coded_error(tmp_path):
    """실제 401은 SDK가 assistant_text로 흘린다 — done 앞에 분류된 error를 끼운다."""
    adapter = FakeAdapter([[
        ChatEvent(type="assistant_text",
                  text='API Error: 401 {"error":{"message":"OAuth token has expired"}}'),
        ChatEvent(type="done"),
    ]])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert [e.type for e in out] == ["assistant_text", "error", "done"]
    assert out[1].code == AUTH_ERROR_CODE
    assert out[1].message  # 사람이 읽을 한 줄 원인


def test_auth_failure_in_error_event_gets_code(tmp_path):
    adapter = FakeAdapter([[
        ChatEvent(type="error", message="Failed to authenticate. Please run /login"),
        ChatEvent(type="done"),
    ]])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert [e.type for e in out] == ["error", "done"]      # 중복 삽입 없음
    assert out[0].code == AUTH_ERROR_CODE
    assert "authenticate" in out[0].message                 # 원문 보존


def test_non_auth_errors_carry_no_code(tmp_path):
    adapter = FakeAdapter([[
        ChatEvent(type="assistant_text", text="정상 응답"),
        ChatEvent(type="error", message="응답 시간 초과(600초)"),
        ChatEvent(type="done"),
    ]])
    mgr = ChatSessionManager(adapter, log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert all(e.code is None for e in out)


def test_adapter_exception_with_auth_shape_gets_code(tmp_path):
    class Boom:
        async def send(self, text, *, workspace, conversation):
            raise RuntimeError("API Error: 401 Invalid bearer token")
            yield  # pragma: no cover — 제너레이터 성립용

        async def reset(self, workspace, conversation=None): ...

    mgr = ChatSessionManager(Boom(), log_dir=tmp_path)
    out = asyncio.run(_drain(mgr.send("hi")))
    assert out[-1].type == "error" and out[-1].code == AUTH_ERROR_CODE
