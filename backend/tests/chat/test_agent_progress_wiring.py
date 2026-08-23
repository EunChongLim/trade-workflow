"""tool_progress가 도구 블로킹 **중에** 실제로 도착하는지 (fix round 1 Important).

test_tool_progress.py는 ``set_progress_callback``을 손으로 배선해 두고
``run_backtest``가 끝난 뒤 리스트를 들여다본다 — agent.py의 실제 배선
(``_run_turn``이 ``set_progress_callback`` → ``emit`` → ``call_soon_threadsafe``로
잇는 것)은 한 번도 안 탄다. 누군가 이걸 옛 ``_pending_actions`` 큐 방식으로
되돌려도 그 테스트들은 전부 그대로 green이다 — 바로 그 회귀를 못 잡는다는
뜻이라 리뷰가 지적했다.

여기서는 실행기(``run()``)가 진행 이벤트를 하나 emit한 뒤 **진짜로 블로킹**
(``threading.Event.wait()``)하게 만들고, 그 이벤트가 어댑터의 스트림을 통해
도착하는 것을 — 실행기가 아직 그 블로킹에서 안 풀려난 상태에서 — 직접
관찰한다. 옛 큐 방식으로 되돌리면 이 테스트는 (그 진행 이벤트가 다음 SDK
메시지 때까지 큐에 갇히므로) 타임아웃으로 실패한다 — pending_actions로
되돌아가는 순간 잡히는 것이 이 테스트의 존재 이유다.

하네스는 test_agent_cancel_wiring.py의 ``_mk_fake_client`` 패턴 재사용 —
``query()`` 안에서 실제 SDK 프로토콜 대신 ``run_backtest``를 직접 부른다.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from datetime import datetime, timezone

import pytest

from swing_trader.chat.agent import ClaudeAgentAdapter
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.run_history import RunHistory, RunRecord
from swing_trader.settings import SettingsStore
from swing_trader.workspaces import WorkspaceStore

_AWAIT_TIMEOUT_SEC = 5.0


class _BlockingRunner:
    """진행 1건을 emit한 뒤 release_event가 set될 때까지 진짜로 멈춘다.

    run_backtest가 동기 블로킹 도구 호출 안에서 도는 실제 상황(4년 백테스트가
    한참 안 돌아오는 것)의 최소 재현 — 여기서 멈추는 게 test가 통제하는
    ``release_event``라는 것만 실제와 다르다.
    """

    def __init__(self, release_event: threading.Event) -> None:
        self._release_event = release_event
        self.progress_calls: list[dict] = []

    def run(self, spec, *, workspace, cancel_event=None, progress=None):
        if progress is not None:
            payload = {
                "tool": "run_backtest",
                "workspace": workspace,
                "node_id": "bt",
                "phase": "진행 중",
                "phase_code": "node_progress",
                "done": 1,
                "total": 1000,
                "elapsed_sec": 0.1,
            }
            self.progress_calls.append(payload)
            progress(payload)
        # 실행기가 아직 "도는 중"이라는 것을 테스트가 직접 통제 — 이 wait()가
        # 안 풀린 채로 진행 이벤트가 소비자까지 도착해야 이 테스트의 주장이 선다.
        self._release_event.wait(timeout=_AWAIT_TIMEOUT_SEC)
        return RunRecord(
            at=datetime.now(timezone.utc),
            run_id="fake-run",
            workspace=workspace,
            reference_time=None,
            node_row_counts={},
        )


def _mk_fake_client(svc: ChatToolService):
    """query() 안에서 run_backtest를 직접 불러 "도구 호출이 블로킹 중"을 재현.

    test_agent_cancel_wiring.py의 동형 헬퍼와 같은 이유로 query()를 트리거
    지점으로 쓴다 — 실제 MCP 프로토콜 왕복이 아니라 "블로킹 중 진행이
    도착하는가"만이 관심사이므로.
    """

    class _FakeClient:
        def __init__(self, options=None) -> None:
            self._options = options

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def query(self, text):
            svc.run_backtest("ai", "exp-1")

        async def receive_response(self):
            return
            yield  # pragma: no cover — 제너레이터 형태 유지용 (도달하지 않음)

    return _FakeClient


@pytest.fixture()
def wired(tmp_path, simple_backtest_spec):
    release_event = threading.Event()
    runner = _BlockingRunner(release_event)
    svc = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        backtest_runner=runner,
    )
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))
    return svc, runner, release_event


async def _first_event_while_still_blocked(adapter, release_event: threading.Event):
    """블로킹이 안 풀린 채로 첫 이벤트를 받는다 — 받은 **뒤에야** 풀어준다.

    옛 _pending_actions 방식으로 되돌아가면 진행 이벤트가 다음 SDK 메시지가
    올 때까지 큐에 갇힌다. 그런데 다음 SDK 메시지는 여기서 존재하지 않고
    (receive_response가 즉시 끝남), 애초에 release_event를 우리가 이 이벤트를
    받은 **뒤에만** set()하므로 — 회귀 시 이 테스트는 통과가 아니라 타임아웃
    으로 실패한다(무한 대기가 아니라 wait_for가 깔끔하게 끊는다).
    """
    agen = adapter.send("hi", workspace="draft", conversation="c1")
    try:
        ev = await asyncio.wait_for(agen.__anext__(), timeout=_AWAIT_TIMEOUT_SEC)
    except TimeoutError:
        pytest.fail(
            "tool_progress가 도구 블로킹 중에 도착하지 않았다 — "
            "on_progress가 emit에 직결되지 않고 _pending_actions 큐로 "
            "돌아간 회귀일 수 있다"
        )
    else:
        # 이 단언이 서는 것은 우리가 아직 release_event를 안 건드렸기
        # 때문이 아니라(그건 항상 참), 실행기의 run()이 그 set()이 있어야만
        # 반환되므로 이 지점에서 turn 전체가 아직 못 끝났다는 사실 때문이다.
        assert not release_event.is_set()
        return ev
    finally:
        release_event.set()  # 실행기를 풀어 턴이 자연 종료되게 — 스레드 누수 방지
        with contextlib.suppress(Exception):
            await agen.aclose()


def test_progress_arrives_while_tool_call_is_still_blocked(tmp_path, wired, monkeypatch):
    """실행기가 아직 안 풀린 상태에서 tool_progress가 스트림에 도착한다."""
    from swing_trader.chat import agent as agent_mod

    svc, runner, release_event = wired
    store = SettingsStore(tmp_path / "settings.json")
    adapter = ClaudeAgentAdapter(svc, settings=store, state_dir=tmp_path / "chat")
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _mk_fake_client(svc))

    ev = asyncio.run(_first_event_while_still_blocked(adapter, release_event))

    assert ev.type == "tool_progress"
    assert ev.progress is not None
    assert ev.progress["tool"] == "run_backtest"
    assert ev.progress["phase_code"] == "node_progress"
    assert runner.progress_calls, "실행기의 progress 콜백이 한 번도 안 불렸다"
