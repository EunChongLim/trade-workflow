"""여러 실험을 열거하고 둘을 나란히 놓는다 — 실험 왕복의 재료."""

import pytest

from swing_trader.chat.run_compare import diff_specs

_WAIT = 5.0


def _run_and_wait(svc, namespace: str, name: str) -> str:
    """run_backtest(Task C1: 배경 실행)을 시작해 완주를 기다리고 **진짜**
    run_history run_id를 반환한다.

    run_backtest가 즉시 돌려주는 job_id는 배경 작업(ActiveRunRegistry) 자신의
    식별자이지 RunHistory의 run_id가 아니다 — list_runs·compare_runs가 찾는
    건 후자이므로, 완료를 기다린 뒤 종료 상태의 result.run_id를 꺼내야 한다.
    슬롯이 사용자당 1개뿐이라 다음 run_backtest를 부르기 전에도 이 대기가
    필요하다(안 그러면 "이미 실행 중"으로 거부된다).
    """
    started = svc.run_backtest(namespace, name)
    assert svc._active_runs.wait_until_finished(started["job_id"], timeout=_WAIT)
    return svc._active_runs.snapshot()["result"]["run_id"]


def test_diff_specs_reports_changed_param():
    a = [{"id": "t", "type": "trade", "params": {"stop_loss": 0.03}}]
    b = [{"id": "t", "type": "trade", "params": {"stop_loss": 0.05}}]
    d = diff_specs(a, [], b, [])
    assert d["changed"] == [
        {"node_id": "t", "param": "stop_loss", "a": 0.03, "b": 0.05}
    ]
    assert d["added"] == [] and d["removed"] == []


def test_diff_specs_reports_added_and_removed_nodes():
    a = [{"id": "x", "type": "filter", "params": {}}]
    b = [{"id": "y", "type": "filter", "params": {}}]
    d = diff_specs(a, [], b, [])
    assert [n["node_id"] for n in d["removed"]] == ["x"]
    assert [n["node_id"] for n in d["added"]] == ["y"]


def test_diff_specs_reports_edge_change():
    d = diff_specs([], [{"source": "a", "target": "b"}], [], [])
    assert d["edges_removed"] == [{"source": "a", "target": "b", "target_port": ""}]


def test_list_runs_returns_newest_first_without_trade_rows(svc_with_runner, saved_ai_spec):
    _run_and_wait(svc_with_runner, "ai", "exp-1")
    _run_and_wait(svc_with_runner, "ai", "exp-1")
    rows = svc_with_runner.list_runs("ai/exp-1")
    assert [r["experiment_index"] for r in rows] == [2, 1]
    assert all("trades" not in r for r in rows)


def test_compare_runs_flags_different_periods(svc_with_runner, saved_ai_spec, saved_ai_spec_other_period):
    a = _run_and_wait(svc_with_runner, "ai", "exp-1")
    b = _run_and_wait(svc_with_runner, "ai", "exp-2")
    out = svc_with_runner.compare_runs(a, b)
    assert out["period_note"] is not None


def test_compare_runs_rejects_unknown_run_id(svc_with_runner):
    with pytest.raises(ValueError, match="찾을 수 없다"):
        svc_with_runner.compare_runs("nope-a", "nope-b")
