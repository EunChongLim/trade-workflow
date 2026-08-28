"""ActiveRunRegistry — 사용자 1인당 배경 백테스트 1건의 상태 기계 (Task C1)."""

from __future__ import annotations

import threading
import time

import pytest

from swing_trader.chat.background_runs import ActiveRunRegistry, start_background_run


def test_snapshot_is_none_before_anything_ever_ran():
    registry = ActiveRunRegistry()
    assert registry.snapshot() is None


def test_start_returns_a_running_slot():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    assert run.status == "running"
    snap = registry.snapshot()
    assert snap["status"] == "running"
    assert snap["workspace"] == "ai/exp-1"
    assert snap["job_id"] == run.job_id


def test_second_start_is_refused_while_first_running():
    registry = ActiveRunRegistry()
    registry.start("ai/exp-1")
    with pytest.raises(ValueError, match="이미.*실행 중"):
        registry.start("ai/exp-2")


def test_finish_records_terminal_status_and_result():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="done", result={"run_id": "real-1"})
    snap = registry.snapshot()
    assert snap["status"] == "done"
    assert snap["result"] == {"run_id": "real-1"}
    assert snap["finished_at"] is not None


def test_finish_records_error_text():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="error", error="백테스트만 실행할 수 있습니다")
    snap = registry.snapshot()
    assert snap["status"] == "error"
    assert snap["error"] == "백테스트만 실행할 수 있습니다"


def test_after_finish_a_new_run_can_start():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="done")
    run2 = registry.start("ai/exp-2")  # 거부되지 않는다 — 슬롯이 비었다
    assert run2.workspace == "ai/exp-2"


def test_progress_updates_are_reflected_in_snapshot():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.report_progress(run.job_id, {"phase_code": "node_progress", "done": 3})
    assert registry.snapshot()["progress"] == {"phase_code": "node_progress", "done": 3}


def test_progress_from_a_stale_job_id_is_ignored():
    """이전 슬롯의 job_id로 들어온 진행 보고는 무시된다 — 현재 슬롯 주인만 쓴다."""
    registry = ActiveRunRegistry()
    run1 = registry.start("ai/exp-1")
    registry.finish(run1.job_id, status="done")
    run2 = registry.start("ai/exp-2")
    registry.report_progress(run1.job_id, {"done": 999})  # 죽은 run의 뒤늦은 보고
    assert registry.snapshot()["progress"] is None
    assert registry.snapshot()["job_id"] == run2.job_id


def test_cancel_returns_false_when_nothing_is_running():
    registry = ActiveRunRegistry()
    assert registry.cancel() is False
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="done")
    assert registry.cancel() is False  # 끝난 런은 취소 대상이 아니다


def test_cancel_sets_the_registrys_own_event():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    assert registry.cancel() is True
    assert run.cancel_event.is_set()


def test_wait_until_finished_blocks_until_finish_is_called():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")

    def _finish_soon() -> None:
        time.sleep(0.05)
        registry.finish(run.job_id, status="done")

    threading.Thread(target=_finish_soon, daemon=True).start()
    assert registry.wait_until_finished(run.job_id, timeout=5.0) is True
    assert registry.snapshot()["status"] == "done"


def test_wait_until_finished_returns_true_immediately_for_unknown_job_id():
    """모르는 job_id(레지스트리가 이미 다른 run으로 넘어감)를 기다리는 건 무의미 — 즉시 True."""
    registry = ActiveRunRegistry()
    assert registry.wait_until_finished("no-such-run", timeout=0.2) is True


# ── acknowledge — 종료 스냅샷 "확인함" (연구실 ✕ 닫기, 실행현황 UI 스펙) ────
# dismiss는 '사실의 삭제'가 아니라 'UI 확인 완료'다 — 슬롯을 비우면 AI의
# read_run_status가 마지막 실패 컨텍스트를 잃으므로 플래그만 세운다.


def test_acknowledge_marks_terminal_snapshot():
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="error", error="NAVER 401")
    assert registry.acknowledge() is True
    snap = registry.snapshot()
    assert snap["acknowledged"] is True
    # 사실은 남는다 — AI가 읽을 에러 텍스트는 그대로.
    assert snap["error"] == "NAVER 401"


def test_acknowledge_refuses_while_running_and_keeps_cancel_alive():
    """running 슬롯은 확인 대상이 아니다 — 그리고 취소 손잡이(cancel_event)는
    어떤 경우에도 다치지 않는다(54분 런의 유일한 정지 수단)."""
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    assert registry.acknowledge() is False
    assert run.cancel_event.is_set() is False
    assert registry.cancel() is True  # 취소는 여전히 산다


def test_acknowledge_returns_false_when_nothing_ever_ran():
    registry = ActiveRunRegistry()
    assert registry.acknowledge() is False


def test_new_run_resets_acknowledged():
    """새 런은 acknowledged=False로 시작한다 — 별도 리셋 코드 없이 start()가
    새 슬롯을 만드는 것으로 자연 리셋."""
    registry = ActiveRunRegistry()
    run = registry.start("ai/exp-1")
    registry.finish(run.job_id, status="done")
    assert registry.acknowledge() is True
    registry.start("ai/exp-2")
    assert registry.snapshot()["acknowledged"] is False


# ── start_background_run — 스레드 통합 ──────────────────────────────────────


class _FakeRunner:
    def __init__(self, *, raises: Exception | None = None) -> None:
        self._raises = raises
        self.calls: list[dict] = []

    def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
        self.calls.append({"workspace": workspace, "cancel_event": cancel_event})
        if self._raises is not None:
            raise self._raises
        from datetime import datetime, timezone

        from swing_trader.run_history import RunRecord

        return RunRecord(
            at=datetime.now(timezone.utc), run_id="rec-1", workspace=workspace,
            reference_time=None, node_row_counts={},
        )


def test_start_background_run_returns_immediately():
    registry = ActiveRunRegistry()
    runner = _FakeRunner()
    out = start_background_run(runner, registry, spec=object(), workspace="ai/exp-1")
    assert out["status"] == "started"
    assert out["workspace"] == "ai/exp-1"
    assert "job_id" in out
    assert registry.wait_until_finished(out["job_id"], timeout=5.0)
    assert registry.snapshot()["status"] == "done"
    # result.run_id는 run_history의 진짜 run_id다 — out["job_id"](이 배경 작업
    # 자체의 식별자)와는 다른 값이라는 것이 이 테스트의 요점.
    assert registry.snapshot()["result"]["run_id"] == "rec-1"


def test_start_background_run_second_call_is_refused_before_any_thread_work():
    """이미 실행 중이면 두 번째 호출은 스레드를 만들기도 전에 거부된다."""
    registry = ActiveRunRegistry()
    release = threading.Event()

    class _BlockingRunner:
        def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
            release.wait(timeout=5.0)
            from datetime import datetime, timezone

            from swing_trader.run_history import RunRecord

            return RunRecord(
                at=datetime.now(timezone.utc), run_id="rec-1", workspace=workspace,
                reference_time=None, node_row_counts={},
            )

    runner = _BlockingRunner()
    first = start_background_run(runner, registry, spec=object(), workspace="ai/exp-1")

    with pytest.raises(ValueError, match="이미.*실행 중"):
        start_background_run(runner, registry, spec=object(), workspace="ai/exp-2")

    release.set()
    assert registry.wait_until_finished(first["job_id"], timeout=5.0)


def test_start_background_run_records_error_status_instead_of_vanishing():
    """실패한 런은 조용히 사라지지 않는다 — error 상태 + 에러 텍스트로 남는다."""
    registry = ActiveRunRegistry()
    runner = _FakeRunner(raises=ValueError("AI는 백테스트만 실행할 수 있습니다"))
    out = start_background_run(runner, registry, spec=object(), workspace="ai/paper")
    assert registry.wait_until_finished(out["job_id"], timeout=5.0)
    snap = registry.snapshot()
    assert snap["status"] == "error"
    assert "백테스트만" in snap["error"]


def test_start_background_run_records_cancelled_status():
    from swing_trader.nodes.errors import PipelineCancelledError

    registry = ActiveRunRegistry()
    runner = _FakeRunner(raises=PipelineCancelledError("취소됨"))
    out = start_background_run(runner, registry, spec=object(), workspace="ai/exp-1")
    assert registry.wait_until_finished(out["job_id"], timeout=5.0)
    snap = registry.snapshot()
    assert snap["status"] == "cancelled"


def test_worker_dying_by_base_exception_still_leaves_terminal_status():
    """`except Exception`은 SystemExit·GeneratorExit 같은 BaseException을 못
    잡는다 — 리뷰 Important 1. 그걸 finally 없이 두면 finish()가 전혀 안
    불려 슬롯이 "running"에 영원히 박제되고, registry.start()는 이후 모든
    실행을 (죽은 스레드 하나 때문에) 계속 거부한다. finally의 강제 종료
    기록이 이걸 막는지, 그리고 그 뒤로 새 실행이 실제로 열리는지 확인한다.
    """

    class _BaseExceptionRunner:
        def run(self, spec, *, workspace, origin=None, cancel_event=None, progress=None):
            raise SystemExit("데몬 스레드가 강제 종료됐다")

    registry = ActiveRunRegistry()
    out = start_background_run(
        _BaseExceptionRunner(), registry, spec=object(), workspace="ai/exp-1"
    )
    assert registry.wait_until_finished(out["job_id"], timeout=5.0)
    snap = registry.snapshot()
    assert snap["status"] == "error"
    assert "비정상 종료" in snap["error"]

    # 슬롯이 정말로 비었다 — 다음 실행이 거부되지 않는다(재현하려던 버그는
    # "영원히 거부"였다).
    run2 = registry.start("ai/exp-2")
    assert run2.workspace == "ai/exp-2"
