"""여러 실험을 열거하고 둘을 나란히 놓는다 — 실험 왕복의 재료."""

import pytest

from swing_trader.chat.run_compare import diff_specs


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
    svc_with_runner.run_backtest("ai", "exp-1")
    svc_with_runner.run_backtest("ai", "exp-1")
    rows = svc_with_runner.list_runs("ai/exp-1")
    assert [r["experiment_index"] for r in rows] == [2, 1]
    assert all("trades" not in r for r in rows)


def test_compare_runs_flags_different_periods(svc_with_runner, saved_ai_spec, saved_ai_spec_other_period):
    a = svc_with_runner.run_backtest("ai", "exp-1")["run_id"]
    b = svc_with_runner.run_backtest("ai", "exp-2")["run_id"]
    out = svc_with_runner.compare_runs(a, b)
    assert out["period_note"] is not None


def test_compare_runs_rejects_unknown_run_id(svc_with_runner):
    with pytest.raises(ValueError, match="찾을 수 없다"):
        svc_with_runner.compare_runs("nope-a", "nope-b")
