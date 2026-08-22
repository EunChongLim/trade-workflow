"""AI 실행기 — 사용자 실행과 같은 코드를 타되, 주문 경로만 잘라낸다."""

import pytest

from swing_trader.chat.backtest_runner import BacktestRunner
from swing_trader.nodes import PipelineSpec
from swing_trader.run_history import RunHistory


@pytest.fixture
def runner(tmp_path, fake_data_source):
    return BacktestRunner(
        data_source=fake_data_source,
        run_history=RunHistory(maxlen=5, path=tmp_path / "run_history.jsonl"),
        user_data_root=tmp_path,
    )


def test_paper_mode_spec_is_refused_before_execution(runner):
    spec = PipelineSpec(
        nodes=[{"id": "t", "type": "trade", "params": {"mode": "실테스트"}}],
        edges=[],
    )
    with pytest.raises(ValueError, match="백테스트만"):
        runner.run(spec, workspace="ai/x")


def test_run_is_recorded_with_workspace_and_experiment_index(runner, simple_backtest_spec):
    rec = runner.run(simple_backtest_spec, workspace="ai/x")
    assert rec.workspace == "ai/x"
    assert rec.experiment_index == 1
    assert rec.in_sample_repeat == 1


def test_same_spec_twice_increments_in_sample_repeat(runner, simple_backtest_spec):
    runner.run(simple_backtest_spec, workspace="ai/x")
    rec = runner.run(simple_backtest_spec, workspace="ai/x")
    assert rec.experiment_index == 2
    assert rec.in_sample_repeat == 2


def test_context_carries_no_order_path(runner, simple_backtest_spec, monkeypatch):
    """주문 경로를 잘라냈는지 — 실행기가 만드는 컨텍스트를 직접 본다."""
    seen = {}

    from swing_trader.nodes import Pipeline

    original = Pipeline.run_with_progress

    def spy(self, *, context, progress_callback=None, cancel_event=None):
        seen["trade_client"] = context.trade_client
        seen["ledger"] = context.ledger
        seen["actor_is_owner"] = context.actor_is_owner
        return original(self, context=context, progress_callback=progress_callback,
                        cancel_event=cancel_event)

    monkeypatch.setattr(Pipeline, "run_with_progress", spy)
    runner.run(simple_backtest_spec, workspace="ai/x")

    assert seen["trade_client"] is None
    assert seen["ledger"] is None
    assert seen["actor_is_owner"] is False  # trade.py의 마지막 방어선이 걸리는 값
