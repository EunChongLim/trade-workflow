"""run_backtest — 저장된 캔버스를 지목해 백그라운드로 **시작**한다 (Task C1).

턴 타임아웃(4년 스펙 헤드리스 실측 23분+)에 계산이 통째로 버려지는 문제를
막기 위해 run_backtest는 더 이상 완주를 기다리지 않는다 — 데몬 스레드로
넘기고 즉시 ``{job_id, workspace, status:"started"}``를 반환한다
(chat/background_runs.py). job_id는 이 배경 작업 자체의 식별자다 — run_history의
진짜 run_id는 완료 후 ``result.run_id``에만 있다. 완료·실패는 ``ActiveRunRegistry``에 쌓이고
``read_run_status``·``svc._active_runs.snapshot()``으로 관찰한다.

여기서는 sleep 대신 ``wait_until_finished``(threading.Event 기반)로 배경
스레드 완료를 결정론적으로 기다린다 — 타이밍에 기대는 테스트는 우연히
통과하는 테스트다.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

import pytest

from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.run_history import RunHistory, RunRecord
from swing_trader.workspaces import WorkspaceStore

_WAIT = 5.0


def _mk_svc(tmp_path, runner, run_history: RunHistory | None = None) -> ChatToolService:
    return ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=run_history or RunHistory(),
        scratch_root=tmp_path / "scratch",
        backtest_runner=runner,
    )


# ── 기본 계약: 즉시 반환 + 백그라운드에서 실제로 끝난다 ──────────────────────


def test_run_backtest_returns_immediately_with_started_status(svc_with_runner, saved_ai_spec):
    out = svc_with_runner.run_backtest("ai", "exp-1")
    assert out["workspace"] == "ai/exp-1"
    assert out["status"] == "started"
    assert "job_id" in out
    # 아직 다른 키(experiment_index·summaries 등)는 없다 — 그건 나중에
    # read_run_status·read_backtest_result로 별도 확인해야 하는 결과다.
    assert set(out.keys()) == {"job_id", "workspace", "status"}


def test_started_run_actually_completes_in_background(svc_with_runner, saved_ai_spec):
    out = svc_with_runner.run_backtest("ai", "exp-1")
    finished = svc_with_runner._active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)
    assert finished, "배경 스레드가 제한 시간 안에 끝나지 않았다"

    status = svc_with_runner.read_run_status()
    assert status["status"] == "done"
    assert status["result"]["experiment_index"] == 1
    assert status["result"]["in_sample_repeat"] == 1


def test_run_records_origin_thread_so_it_appears_in_that_canvas_history(
    svc_with_runner, saved_ai_spec
):
    """draft 대화에서 시킨 ai/ 대리 실행은 draft 실험 목록에 편입된다 (이슈 09).

    어댑터가 매 턴 set_current_workspace로 대화 캔버스를 알려주므로, 그 키가
    런 기록의 origin으로 남아 GET /run-history?workspace=draft·AI list_runs
    양쪽에서 같은 목록을 만든다.
    """
    svc_with_runner.set_current_workspace("draft")
    out = svc_with_runner.run_backtest("ai", "exp-1")
    assert svc_with_runner._active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)

    recs = svc_with_runner._run_history.list_for("draft")
    assert len(recs) == 1
    assert recs[0].workspace == "ai/exp-1" and recs[0].origin == "draft"
    # AI 도구 목록도 같은 술어 — workspace 인자 없이 현재 대화 캔버스 기준
    listed = svc_with_runner.list_runs()
    assert [r["workspace"] for r in listed] == ["ai/exp-1"]


def test_read_run_status_reports_no_run_when_nothing_ever_started(svc_with_runner):
    assert svc_with_runner.read_run_status() == {"message": "실행 중인 백테스트가 없습니다"}


# ── 참조 검증은 시작 시점에 동기로 거부된다 ─────────────────────────────────


def test_missing_workspace_is_refused(svc_with_runner):
    with pytest.raises(ValueError, match="찾을 수 없다"):
        svc_with_runner.run_backtest("ai", "nope")


def test_bad_namespace_is_refused(svc_with_runner):
    with pytest.raises(ValueError, match="허용되지 않은 namespace"):
        svc_with_runner.run_backtest("evil", "x")


def test_action_event_is_emitted_on_start(svc_with_runner, saved_ai_spec, actions):
    svc_with_runner.run_backtest("ai", "exp-1")
    kinds = [a["kind"] for a in actions]
    assert "backtest_started" in kinds


# ── 안전 가드: 비-백테스트 스펙은 스레드가 뜨기도 전에 동기로 거부된다 ──────
# (리뷰 sweep 7 — 예전엔 이 판정이 BacktestRunner.run() 안, 즉 배경 스레드
# 안에서만 일어나 AI는 status:"started"를 받고서야 read_run_status로 거부를
# 알 수 있었다. 시스템 프롬프트가 그 도구를 반복 폴링하지 말라고 명시로
# 시키니, AI가 같은 턴 안에서 거부를 놓칠 수 있었다는 뜻이다.)


def test_paper_mode_workspace_is_refused_synchronously_before_any_thread(
    svc_with_runner, saved_paper_spec
):
    """거부는 스레드를 만들기도 전에, 호출 스택 그대로 ValueError로 온다.

    ``ai_run_violation_message``를 스레드 안(BacktestRunner.run())으로
    "옮긴" 게 아니라 tools.run_backtest 진입 시점에도 한 번 더 걸어
    이중화한 것이라, 스레드 안 판정(4겹 방어의 첫 겹)은 그대로 남아 있다 —
    아래에서 registry 슬롯이 아예 열리지 않았음(=스레드가 뜨지 않았음)으로
    확인한다.
    """
    with pytest.raises(ValueError, match="백테스트만"):
        svc_with_runner.run_backtest("ai", "paper")

    # 슬롯이 아예 안 열렸다 — 거부가 스레드 진입 전에 끝났다는 증거.
    assert svc_with_runner.read_run_status() == {"message": "실행 중인 백테스트가 없습니다"}


def test_paper_mode_workspace_is_still_refused_inside_the_background_thread(
    tmp_path, fake_data_source, saved_paper_spec
):
    """동기 관문을 우회해도(=svc.run_backtest를 거치지 않고) 스레드 안 판정이

    독립적으로 여전히 막는다 — 방어 4겹의 첫 겹은 이관이 아니라 이중화라는
    것을 직접 확인한다(``BacktestRunner.run()``을 그대로 배경 스레드로
    태워서, tools.py의 동기 체크를 거치지 않고도 거부되는지 본다).
    """
    from swing_trader.chat.backtest_runner import BacktestRunner
    from swing_trader.chat.background_runs import ActiveRunRegistry, start_background_run
    from swing_trader.run_history import RunHistory

    runner = BacktestRunner(
        data_source=fake_data_source, run_history=RunHistory(), user_data_root=tmp_path
    )
    registry = ActiveRunRegistry()
    out = start_background_run(
        runner, registry, saved_paper_spec, workspace="ai/paper"
    )
    assert out["status"] == "started"  # tools.py 관문을 안 거쳤으니 시작 자체는 막히지 않는다

    finished = registry.wait_until_finished(out["job_id"], timeout=_WAIT)
    assert finished
    snap = registry.snapshot()
    assert snap["status"] == "error"
    assert "백테스트만" in snap["error"]


# ── 사용자 1인당 1건 — 두 번째 시작은 거부된다 ──────────────────────────────


class _BlockingRunner:
    """release가 set될 때까지 진짜로 멈추는 fake 실행기 — 동시 실행 거부를

    타이밍 없이 결정론적으로 관찰하기 위한 도구다."""

    def __init__(self) -> None:
        self.release = threading.Event()

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        self.release.wait(timeout=_WAIT)
        return RunRecord(
            at=datetime.now(timezone.utc), run_id="fake-run", workspace=workspace,
            reference_time=None, node_row_counts={},
        )


def test_second_start_is_refused_while_first_still_running(tmp_path, simple_backtest_spec):
    runner = _BlockingRunner()
    svc = _mk_svc(tmp_path, runner)
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))

    first = svc.run_backtest("ai", "exp-1")
    assert first["status"] == "started"

    # registry.start()는 두 번째 호출자의 스레드가 아니라 이 호출 안에서
    # 동기로 판정한다 — release를 아직 안 풀었는데도(레이스 없이) 즉시 거부돼야 한다.
    with pytest.raises(ValueError, match="이미.*실행 중"):
        svc.run_backtest("ai", "exp-1")

    runner.release.set()
    assert svc._active_runs.wait_until_finished(first["job_id"], timeout=_WAIT)
    # 첫 실행이 끝난 뒤에는 다시 시작할 수 있다 — 슬롯이 하나뿐이지 영구
    # 잠금이 아니다.
    svc.write_workspace("ai", "exp-2", simple_backtest_spec.model_dump(mode="json"))
    second = svc.run_backtest("ai", "exp-2")
    assert second["status"] == "started"


# ── 취소가 실제로 실행 중인 백테스트를 멈춘다 ───────────────────────────────


class _CancelAwareRunner:
    """실제 BacktestRunner처럼 cancel_event 체크포인트에서 PipelineCancelledError."""

    def __init__(self) -> None:
        self.started = threading.Event()

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        self.started.set()
        while not cancel_event.is_set():
            time.sleep(0.01)
        raise PipelineCancelledError("취소됨")


def test_cancel_stops_a_running_backtest(tmp_path, simple_backtest_spec):
    runner = _CancelAwareRunner()
    svc = _mk_svc(tmp_path, runner)
    svc.write_workspace("ai", "exp-1", simple_backtest_spec.model_dump(mode="json"))

    out = svc.run_backtest("ai", "exp-1")
    assert runner.started.wait(timeout=_WAIT), "배경 스레드가 실행기까지 도달하지 못했다"

    cancelled = svc._active_runs.cancel()
    assert cancelled is True

    finished = svc._active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)
    assert finished, "취소 신호를 보냈는데도 배경 스레드가 안 끝났다"

    status = svc.read_run_status()
    assert status["status"] == "cancelled"


def test_cancel_with_nothing_running_returns_false(tmp_path, simple_backtest_spec):
    runner = _BlockingRunner()
    svc = _mk_svc(tmp_path, runner)
    assert svc._active_runs.cancel() is False
