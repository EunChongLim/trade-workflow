"""BacktestNode 단위 테스트 (작업 단위 3a: 단일 시점, sub-pipeline 1회 실행).

본격 시뮬레이션 엔진(시점 N개, 진입/청산, 거래내역)은 작업 단위 3b에서.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.backtest import BacktestNode


class _FakeSubRunner:
    """``sub_runner.run_at(ref_time)``을 가짜로 — fixed_result를 그대로 반환."""

    def __init__(self, fixed_result):
        self._fixed = fixed_result
        self.calls: list = []

    def run_at(self, reference_time):
        self.calls.append(reference_time)
        return self._fixed


def test_backtest_metadata():
    # 메타 노드 — NodeCategory는 별도 (Backtest 전용). 일단 type_name/display_name 검증.
    assert BacktestNode.type_name == "backtest"
    assert BacktestNode.display_name == "백테스트"


def test_backtest_invokes_sub_runner_at_context_reference_time():
    # 작업 단위 3a: 단일 시점 — context.now() 또는 reference_time로 sub-pipeline 1회 실행.
    from swing_trader.nodes import PipelineResult

    fixed = PipelineResult(
        node_results={"terminal": [{"ticker": "005930"}, {"ticker": "000660"}]},
        terminal_node_ids=["terminal"],
    )
    runner = _FakeSubRunner(fixed)
    ctx = ExecutionContext(reference_time=date(2025, 1, 15))

    node = BacktestNode(BacktestNode.Params())
    out = node.run_meta(runner, ctx)

    assert runner.calls == [date(2025, 1, 15)]
    assert list(out["ticker"]) == ["005930", "000660"]


def test_backtest_raises_when_sub_pipeline_has_no_terminal():
    from swing_trader.nodes import PipelineResult

    runner = _FakeSubRunner(
        PipelineResult(node_results={}, terminal_node_ids=[])
    )
    node = BacktestNode(BacktestNode.Params())
    ctx = ExecutionContext(reference_time=date(2025, 1, 15))

    with pytest.raises(Exception, match="terminal"):
        node.run_meta(runner, ctx)


# ----------------------------- Pipeline 통합 -----------------------------


def test_pipeline_runs_backtest_meta_node_replaying_sub_pipeline():
    """Source → Backtest 그래프 — Pipeline이 메타 노드 만나면 sub_spec 추출 + sub_runner 호출."""
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.registry import clear_registry, register_node
    from tests.nodes._dummies import DummySource

    clear_registry()
    register_node(DummySource)
    register_node(BacktestNode)

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="bt", type="backtest"),
        ],
        edges=[EdgeSpec(source="src", target="bt")],
        reference_time=date(2025, 1, 15),
    )
    result = Pipeline(spec).run()

    # Backtest 결과 = sub-pipeline의 terminal(src)의 결과 그대로
    bt_rows = result.node_results["bt"]
    assert {row["ticker"] for row in bt_rows} == {"005930", "000660", "035420"}
    assert result.terminal_node_ids == ["bt"]
