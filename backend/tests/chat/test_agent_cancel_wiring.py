"""턴 취소 배선 회귀 (Fix round 1 Important 2).

agent.py의 send()가 ⏹로 "지금 도는 백테스트"를 끊으려면 세 다리가 다 이어져야
한다: ① 턴 시작 시 adapter가 만든 threading.Event가 set_cancel_event로
ChatToolService에 들어가고 → ② run_backtest가 그 **같은 객체**를 실행기(runner)에
넘기고 → ③ 소비자가 aclose()하면 그 객체가 실제로 .set()된다. asyncio
task.cancel()은 SDK 왕복만 끊을 뿐 run_backtest의 동기 실행 루프는 못 끊는다는
것이 agent.py의 배선 주석이 스스로 밝히는 이유이므로, "task가 취소됐다"가 아니라
"실행기가 받은 cancel_event가 바로 그 객체이고, 그 객체가 실제로 set된다"를
직접 증명한다. `self._tools.set_cancel_event(cancel_event)` 줄이 빠지면 이
테스트는 실패해야 한다 — svc의 기본 cancel_event(None)가 그대로 실행기까지
흘러가 `None.is_set()`에서 AttributeError가 난다.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timezone

import pytest

from swing_trader.chat.agent import ClaudeAgentAdapter
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.run_history import RunHistory, RunRecord
from swing_trader.settings import SettingsStore
from swing_trader.workspaces import WorkspaceStore


class _FakeRunner:
    """BacktestRunner duck-type — 실제로 돌리지 않고 받은 cancel_event만 기록한다."""

    def __init__(self) -> None:
        self.received_cancel_events: list[threading.Event | None] = []

    def run(self, spec, *, workspace, cancel_event=None, progress=None):
        self.received_cancel_events.append(cancel_event)
        return RunRecord(
            at=datetime.now(timezone.utc),
            run_id="fake-run",
            workspace=workspace,
            reference_time=None,
            node_row_counts={},
        )


def _mk_fake_client(svc: ChatToolService):
    """실제 SDK 프로토콜 대신 "턴 도중 run_backtest 도구가 호출됐다"만 흉내낸다.

    진짜 SDK는 MCP 프로토콜로 우리 @tool 함수를 부르지만, 이 테스트의 관심사는
    그 프로토콜이 아니라 호출 시점에 서비스가 들고 있는 cancel_event이므로
    query() 안에서 서비스 메서드를 직접 부른다. receive_response는 첫 메시지로
    (drain된) action 이벤트를 흘려보낸 뒤, 두 번째 메시지 전에 진짜로 await하며
    멈춰 있어 — 이 사이가 테스트가 aclose()로 턴을 끊을 창(window)이다.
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
            yield object()  # pending action(backtest_ran) drain을 트리거
            await asyncio.sleep(0.2)  # 진짜 중단점 — 이 사이에 테스트가 aclose()
            yield object()

    return _FakeClient


@pytest.fixture()
def wired(tmp_path, simple_backtest_spec):
    """ai/exp-1에 유효한 백테스트 스펙을 저장해둔 서비스 + cancel_event를 기록하는 fake 실행기."""
    runner = _FakeRunner()
    svc = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        backtest_runner=runner,
    )
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))
    return svc, runner


async def _cancel_after_first_event(adapter) -> None:
    agen = adapter.send("hi", workspace="draft", conversation="c1")
    try:
        await agen.__anext__()  # backtest_ran action — 실행기가 cancel_event를 받은 뒤
    finally:
        await agen.aclose()  # 소비자 중단 — 여기서 어댑터가 cancel_event.set()해야 한다


def test_cancel_event_reaching_runner_is_the_one_the_adapter_sets(
    tmp_path, wired, monkeypatch
):
    """실행기가 받은 cancel_event가 소비자 중단 시 진짜 set()되는 바로 그 객체다."""
    from swing_trader.chat import agent as agent_mod

    svc, runner = wired
    store = SettingsStore(tmp_path / "settings.json")
    adapter = ClaudeAgentAdapter(svc, settings=store, state_dir=tmp_path / "chat")
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _mk_fake_client(svc))

    asyncio.run(_cancel_after_first_event(adapter))

    assert len(runner.received_cancel_events) == 1, "run_backtest가 호출되지 않았다"
    received = runner.received_cancel_events[0]
    assert isinstance(received, threading.Event), (
        "실행기가 cancel_event를 못 받았다 — set_cancel_event 배선이 빠졌을 수 있다"
    )
    assert received.is_set(), (
        "소비자가 aclose()했는데도 실행기가 받은 cancel_event가 set()되지 않았다"
    )
