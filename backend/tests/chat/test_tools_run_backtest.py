"""run_backtest — 저장된 캔버스를 지목해 실행한다."""

import pytest


def test_runs_saved_workspace_and_returns_experiment_counters(svc_with_runner, saved_ai_spec):
    out = svc_with_runner.run_backtest("ai", "exp-1")
    assert out["workspace"] == "ai/exp-1"
    assert out["experiment_index"] == 1
    assert out["in_sample_repeat"] == 1
    assert "run_id" in out
    assert isinstance(out["summaries"], list)


def test_second_identical_run_reports_in_sample_repeat(svc_with_runner, saved_ai_spec):
    svc_with_runner.run_backtest("ai", "exp-1")
    out = svc_with_runner.run_backtest("ai", "exp-1")
    assert out["in_sample_repeat"] == 2


def test_missing_workspace_is_refused(svc_with_runner):
    with pytest.raises(ValueError, match="찾을 수 없다"):
        svc_with_runner.run_backtest("ai", "nope")


def test_bad_namespace_is_refused(svc_with_runner):
    with pytest.raises(ValueError, match="허용되지 않은 namespace"):
        svc_with_runner.run_backtest("evil", "x")


def test_paper_mode_workspace_is_refused(svc_with_runner, saved_paper_spec):
    with pytest.raises(ValueError, match="백테스트만"):
        svc_with_runner.run_backtest("ai", "paper")


def test_action_event_is_emitted(svc_with_runner, saved_ai_spec, actions):
    svc_with_runner.run_backtest("ai", "exp-1")
    kinds = [a["kind"] for a in actions]
    assert "backtest_ran" in kinds
