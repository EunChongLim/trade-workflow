"""배경 백테스트 상태 REST — GET/POST /runs/active (Task C1).

workspaces·run-history API와 동일하게 작은 fake app으로 라우터 격리 검증한다
(``scoped_app`` — 진짜 게이트 + 진짜 사용자 저장소).

가장 중요한 테스트는 마지막 것이다: 채팅 ⏹가 더는 배경 실행에 닿지 못하므로
(agent.py 참조), 이 취소 엔드포인트가 **실제로 실행 중인 백테스트를 멈추는가**를
sleep이 아니라 threading.Event로 결정론적으로 증명한다.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from swing_trader.api.active_runs import router as active_runs_router
from swing_trader.chat.background_runs import start_background_run
from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.run_history import RunRecord

from ..conftest import scoped_app

_WAIT = 5.0


def _app(tmp_path):
    return scoped_app(active_runs_router, root=tmp_path)


def test_get_active_is_empty_shape_when_nothing_ever_ran(tmp_path):
    app, _stores = _app(tmp_path)
    c = TestClient(app)

    r = c.get("/runs/active")

    assert r.status_code == 200
    body = r.json()
    assert body == {
        "job_id": None, "workspace": None, "status": None, "started_at": None,
        "finished_at": None, "progress": None, "error": None, "result": None,
        "acknowledged": None,
    }


def test_get_active_reflects_a_running_snapshot(tmp_path):
    app, stores = _app(tmp_path)
    run = stores.active_runs.start("ai/exp-1")
    stores.active_runs.report_progress(run.job_id, {"phase_code": "node_progress", "done": 3})
    c = TestClient(app)

    body = c.get("/runs/active").json()

    assert body["status"] == "running"
    assert body["workspace"] == "ai/exp-1"
    assert body["job_id"] == run.job_id
    assert body["progress"] == {"phase_code": "node_progress", "done": 3}


def test_get_active_reflects_the_last_finished_run(tmp_path):
    app, stores = _app(tmp_path)
    run = stores.active_runs.start("ai/exp-1")
    stores.active_runs.finish(run.job_id, status="done", result={"run_id": "real-1"})
    c = TestClient(app)

    body = c.get("/runs/active").json()

    assert body["status"] == "done"
    assert body["result"] == {"run_id": "real-1"}
    assert body["finished_at"] is not None


def test_cancel_returns_404_when_nothing_is_running(tmp_path):
    app, _stores = _app(tmp_path)
    c = TestClient(app)

    r = c.post("/runs/active/cancel")

    assert r.status_code == 404


def test_cancel_returns_404_after_a_run_already_finished(tmp_path):
    app, stores = _app(tmp_path)
    run = stores.active_runs.start("ai/exp-1")
    stores.active_runs.finish(run.job_id, status="done")
    c = TestClient(app)

    assert c.post("/runs/active/cancel").status_code == 404


# ── POST /runs/active/dismiss — 종료 스냅샷 확인(✕ 닫기) ────────────────────


def test_dismiss_acknowledges_a_finished_error_run(tmp_path):
    app, stores = _app(tmp_path)
    run = stores.active_runs.start("ai/exp-1")
    stores.active_runs.finish(run.job_id, status="error", error="NAVER 401")
    c = TestClient(app)

    r = c.post("/runs/active/dismiss")

    assert r.status_code == 200
    assert r.json() == {"ok": True}
    body = c.get("/runs/active").json()
    assert body["acknowledged"] is True
    # 슬롯은 비우지 않는다 — AI read_run_status가 읽을 사실은 남는다.
    assert body["status"] == "error"
    assert body["error"] == "NAVER 401"


def test_dismiss_returns_404_while_running_without_cancelling(tmp_path):
    app, stores = _app(tmp_path)
    stores.active_runs.start("ai/exp-1")
    c = TestClient(app)

    assert c.post("/runs/active/dismiss").status_code == 404
    body = c.get("/runs/active").json()
    assert body["status"] == "running"  # 실행에 아무 부작용 없음
    assert c.post("/runs/active/cancel").status_code == 200  # 취소는 산다


def test_dismiss_returns_404_when_nothing_ever_ran(tmp_path):
    app, _stores = _app(tmp_path)
    c = TestClient(app)
    assert c.post("/runs/active/dismiss").status_code == 404


class _CancelAwareRunner:
    """실제 BacktestRunner처럼 cancel_event 체크포인트에서 PipelineCancelledError.

    ``started`` 이벤트로 "지금 진짜로 실행 중"을 관찰 가능하게 만든다 — sleep
    없이 취소 요청을 정확한 타이밍에 보낼 수 있게 하기 위해서다.
    """

    def __init__(self) -> None:
        self.started = threading.Event()

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        self.started.set()
        while not cancel_event.is_set():
            threading.Event().wait(0.01)
        raise PipelineCancelledError("취소됨")


def test_cancel_actually_stops_a_running_backtest(tmp_path):
    """이 테스트가 이 작업의 핵심 주장이다 — REST 취소가 실제로 실행을 멈춘다."""
    app, stores = _app(tmp_path)
    runner = _CancelAwareRunner()
    started = start_background_run(runner, stores.active_runs, spec=object(), workspace="ai/exp-1")
    assert runner.started.wait(timeout=_WAIT), "배경 스레드가 실행기까지 도달하지 못했다"

    c = TestClient(app)
    r = c.post("/runs/active/cancel")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

    finished = stores.active_runs.wait_until_finished(started["job_id"], timeout=_WAIT)
    assert finished, "취소 요청을 보냈는데도 배경 스레드가 안 끝났다"

    body = c.get("/runs/active").json()
    assert body["status"] == "cancelled"


def test_result_field_survives_a_normal_completion(tmp_path):
    """정상 완주(취소 아님)도 GET으로 그대로 보인다 — 취소 테스트와의 대조군."""
    app, stores = _app(tmp_path)

    class _InstantRunner:
        def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
            return RunRecord(
                at=datetime.now(timezone.utc), run_id="rec-1", workspace=workspace,
                reference_time=None, node_row_counts={}, experiment_index=1,
                in_sample_repeat=1,
            )

    out = start_background_run(_InstantRunner(), stores.active_runs, spec=object(), workspace="ai/exp-1")
    assert stores.active_runs.wait_until_finished(out["job_id"], timeout=_WAIT)

    c = TestClient(app)
    body = c.get("/runs/active").json()
    assert body["status"] == "done"
    assert body["result"]["run_id"] == "rec-1"
    assert body["result"]["experiment_index"] == 1
