"""턴 취소가 배경 백테스트에 닿지 않는다 — Task C1의 의도된 격리를 증명한다.

옛 설계(턴 안에서 블로킹)에서는 소비자가 ``aclose()``하면 어댑터가 턴의
``cancel_event``를 set()해 실행기까지 전파했다(그 배선을 검증하던
test_agent_cancel_wiring.py는 이 작업에서 제거됨 — 검증 대상 자체가 없어졌다).
지금은 run_backtest가 도구 호출 즉시 반환하고 실제 실행은 별도 데몬 스레드로
넘어가므로, 그 스레드는 ``ActiveRunRegistry``가 만든 **자신만의**
``cancel_event``를 받는다 — 턴의 취소와는 완전히 별개다.

여기서는 그 격리를 직접 증명한다: 턴 안에서 run_backtest를 호출해 배경 실행을
띄운 뒤, 소비자가 aclose()로 턴을 끊어도 배경 실행의 cancel_event는 set되지
않는다는 것을 fake 실행기로 관찰한다. 취소하려면 ``ActiveRunRegistry.cancel()``
(REST: ``POST /runs/active/cancel``)을 직접 불러야 한다는 것도 함께 보인다.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from datetime import datetime, timezone

from swing_trader.chat.agent import ClaudeAgentAdapter
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.run_history import RunHistory, RunRecord
from swing_trader.settings import SettingsStore
from swing_trader.workspaces import WorkspaceStore

_WAIT = 5.0


class _FakeRunner:
    """실행기가 받은 cancel_event를 기록해 둔다 — 진짜로 돌리지 않고 즉시 block."""

    def __init__(self) -> None:
        self.received_cancel_events: list[threading.Event] = []
        self.release = threading.Event()

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        self.received_cancel_events.append(cancel_event)
        self.release.wait(timeout=_WAIT)
        return RunRecord(
            at=datetime.now(timezone.utc), run_id="fake-run", workspace=workspace,
            reference_time=None, node_row_counts={},
        )


def _mk_fake_client(svc: ChatToolService):
    """test_background_run_progress.py의 패턴과 동형 — query() 안에서 run_backtest를 직접 호출한다.

    run_backtest는 이제 즉시 반환하므로(배경 스레드로 넘어감), receive_response가
    바로 끝나도 턴은 자연 종료(done)된다 — 예전처럼 도구 호출 안에서 멈춰 있지
    않는다는 것 자체가 이 작업의 핵심 변화다.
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
            yield  # pragma: no cover — 제너레이터 형태 유지용

    return _FakeClient


async def _drain(adapter, **kw):
    agen = adapter.send("hi", **kw)
    try:
        return [e async for e in agen]
    finally:
        with contextlib.suppress(Exception):
            await agen.aclose()


def test_turn_completion_does_not_cancel_the_background_run(
    tmp_path, simple_backtest_spec, monkeypatch
):
    """턴이 끝나도(aclose 경유) 배경 실행의 cancel_event는 set되지 않는다."""
    from swing_trader.chat import agent as agent_mod

    runner = _FakeRunner()
    svc = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        backtest_runner=runner,
    )
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))

    store = SettingsStore(tmp_path / "settings.json")
    adapter = ClaudeAgentAdapter(svc, settings=store, state_dir=tmp_path / "chat")
    monkeypatch.setattr(agent_mod, "ClaudeSDKClient", _mk_fake_client(svc))
    out = asyncio.run(_drain(adapter, workspace="draft", conversation="c1"))

    # 턴은 배경 실행을 기다리지 않고 정상 종료된다.
    assert out[-1].type == "done"

    # 실행기가 cancel_event를 받긴 했다(레지스트리가 만든 자신의 것) — 그러나
    # 턴이 끝나거나 aclose된 것과는 무관하게, 그 이벤트는 set되지 않은 채다.
    assert len(runner.received_cancel_events) == 1
    assert not runner.received_cancel_events[0].is_set(), (
        "턴 종료가 배경 실행의 cancel_event를 건드렸다 — 격리가 깨졌다. "
        "취소는 ActiveRunRegistry.cancel()(REST: POST /runs/active/cancel)로만 해야 한다."
    )

    # 레지스트리를 통한 취소는 실제로 닿는다 — 같은 객체이므로.
    assert svc._active_runs.cancel() is True
    assert runner.received_cancel_events[0].is_set()

    runner.release.set()
    assert svc._active_runs.wait_until_finished(
        svc._active_runs.snapshot()["job_id"], timeout=_WAIT
    )
