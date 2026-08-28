"""run_backtest의 진행 보이스 — 배경 실행 중에도 read_run_status로 보인다 (Task C1).

이전 설계(턴 안에서 블로킹)에서는 진행이 ``set_progress_callback``으로 어댑터의
emit에 직결돼야 "블로킹 중에도 UI에 보인다"였다. 지금은 run_backtest 자체가
블로킹하지 않으므로 그 배선은 사라졌다(agent.py) — 대신 진행은
``ActiveRunRegistry``에 쌓이고, 실행이 **아직 끝나지 않은 채로**
``read_run_status``가 그 스냅샷을 돌려주는지를 증명해야 이 계약이 선다.

sleep으로 타이밍을 맞추면 우연히 통과하는 테스트가 된다 — 그래서 fake
실행기가 progress 콜백을 부른 뒤 release_event로 **진짜로 멈춰** 있게 하고,
그 사이 메인 스레드가 read_run_status를 불러 "아직 running인데 progress가
이미 와 있다"를 직접 관찰한다.
"""

from __future__ import annotations

import threading

from swing_trader.chat.backtest_runner import BacktestRunner
from swing_trader.nodes import Pipeline
from swing_trader.run_history import RunHistory

_WAIT = 5.0


class _BlockingProgressRunner:
    """진행 1건을 보고한 뒤 release_event가 set될 때까지 진짜로 멈춘다."""

    def __init__(self, release_event: threading.Event) -> None:
        self._release_event = release_event
        self.progress_calls: list[dict] = []

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        if progress is not None:
            payload = {
                "tool": "run_backtest", "workspace": workspace, "node_id": "bt",
                "phase": "진행 중", "phase_code": "node_progress",
                "done": 1, "total": 1000, "elapsed_sec": 0.1,
            }
            self.progress_calls.append(payload)
            progress(payload)
        self._release_event.wait(timeout=_WAIT)
        from datetime import datetime, timezone

        from swing_trader.run_history import RunRecord

        return RunRecord(
            at=datetime.now(timezone.utc), run_id="fake-run", workspace=workspace,
            reference_time=None, node_row_counts={},
        )


def test_last_progress_snapshot_survives_completion(svc_with_runner, saved_ai_spec):
    """진짜 BacktestRunner(fake_data_source)로 완주시킨 뒤, read_run_status의
    progress가 실제 파이프라인 이벤트 shape를 담고 있는지 확인한다 — 완료
    후에도 마지막 진행 스냅샷이 사라지지 않아야 한다("실행이 아직 도는 중"
    창은 실행이 너무 빨라 여기서 잡기 어렵다 — 그건 아래
    test_progress_arrives_while_backtest_is_still_blocked가 fake 실행기로
    직접 잡는다)."""
    out = svc_with_runner.run_backtest("ai", "exp-1")
    assert svc_with_runner._active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)

    status = svc_with_runner.read_run_status()
    assert status["status"] == "done"
    progress = status["progress"]
    assert progress is not None, "완료 시점에도 마지막 progress 스냅샷이 남아 있어야 한다"
    assert progress["tool"] == "run_backtest"
    assert progress["workspace"] == "ai/exp-1"
    # 마지막으로 도착한 진행은 lifecycle 이벤트(finished) — node_progress가
    # 스로틀로 눌렸어도 finished는 항상 통과한다(backtest_runner.py 참조).
    assert progress["phase_code"] == "finished"


def test_progress_arrives_while_backtest_is_still_blocked(
    tmp_path, fake_data_source, simple_backtest_spec
):
    """실행기가 아직 안 풀린 상태에서 read_run_status가 그 진행을 보여준다.

    이것이 진짜 회귀 가드다 — progress 콜백이 registry에 쌓이는 게 아니라
    실행이 끝난 뒤에만 채워지는 방식으로 되돌아가면, release 전 스냅샷의
    progress가 None이 되어 이 assert가 실패한다.
    """
    from swing_trader.chat.snapshots import WorkspaceSnapshotStore
    from swing_trader.chat.tools import ChatToolService
    from swing_trader.workspaces import WorkspaceStore

    release_event = threading.Event()
    runner = _BlockingProgressRunner(release_event)
    svc = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        backtest_runner=runner,
    )
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))

    try:
        out = svc.run_backtest("ai", "exp-1")
        # progress_calls가 채워질 때까지 짧게 기다린다(배경 스레드 시작 지연) —
        # sleep 폴링이 아니라 fake 실행기 안의 리스트 자체를 조건으로 삼는다.
        import time

        deadline = time.monotonic() + _WAIT
        while not runner.progress_calls and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runner.progress_calls, "실행기의 progress 콜백이 한 번도 안 불렸다"

        status = svc.read_run_status()
        # 아직 release하지 않았으므로 실행기는 진짜로 멈춰 있다 — 그런데도
        # progress는 이미 도착해 있어야 한다.
        assert status["status"] == "running"
        assert status["progress"]["phase_code"] == "node_progress"
    finally:
        release_event.set()
        svc._active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)


def test_node_progress_is_throttled_but_lifecycle_events_always_pass(
    tmp_path, fake_data_source, simple_backtest_spec, monkeypatch
):
    """BacktestRunner 자체의 스로틀 계약은 그대로다 — run_backtest가 배경으로
    옮겨간 것과 무관하게, runner.run()의 progress 콜백 스로틀 로직은 손대지
    않았다(Task C1은 BacktestRunner.run()을 바꾸지 않는다).
    """
    from swing_trader.chat import backtest_runner as runner_mod

    fake_now = [0.0]

    def fake_monotonic() -> float:
        return fake_now[0]

    monkeypatch.setattr(runner_mod.time, "monotonic", fake_monotonic)

    original_run_with_progress = Pipeline.run_with_progress

    def flood_then_run(self, *, context, progress_callback=None, cancel_event=None):
        if progress_callback is not None:
            for i in range(1000):
                fake_now[0] += 0.01
                progress_callback(
                    {"type": "node_progress", "node_id": "bt", "done": i, "total": 1000}
                )
        return original_run_with_progress(
            self, context=context, progress_callback=progress_callback,
            cancel_event=cancel_event,
        )

    monkeypatch.setattr(Pipeline, "run_with_progress", flood_then_run)

    received: list[dict] = []
    runner = BacktestRunner(
        data_source=fake_data_source,
        run_history=RunHistory(),
        user_data_root=tmp_path,
    )
    runner.run(simple_backtest_spec, workspace="ai/exp-1", progress=received.append)

    node_progress_received = [e for e in received if e["phase_code"] == "node_progress"]
    assert 0 < len(node_progress_received) <= 10, (
        f"스로틀이 안 걸린 것으로 보인다 — {len(node_progress_received)}개 통과"
    )

    lifecycle_codes = [e["phase_code"] for e in received if e["phase_code"] != "node_progress"]
    assert "started" in lifecycle_codes
    assert "finished" in lifecycle_codes
