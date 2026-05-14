import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, FilterNode, ParamsBase
from swing_trader.nodes.errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineValidationError,
)
from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    Pipeline,
    PipelineResult,
    PipelineSpec,
)
from swing_trader.nodes.registry import register_node

from ._dummies import (
    DummyAddColumn,
    DummyCombine,
    DummyDropRows,
    DummyFailing,
    DummyOutput,
    DummySource,
)


def _register_basic_dummies():
    register_node(DummySource)
    register_node(DummyAddColumn)
    register_node(DummyDropRows)
    register_node(DummyOutput)
    register_node(DummyCombine)
    register_node(DummyFailing)


def test_node_spec_parse_minimal():
    node = NodeSpec(id="n1", type="dummy_source")
    assert node.id == "n1"
    assert node.type == "dummy_source"
    assert node.params == {}


def test_node_spec_parse_with_params():
    node = NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1})
    assert node.params == {"keep_top_n": 1}


def test_node_spec_rejects_empty_id():
    with pytest.raises(Exception):
        NodeSpec(id="", type="x")


def test_edge_spec_parse():
    edge = EdgeSpec(source="a", target="b")
    assert edge.source == "a"
    assert edge.target == "b"


def test_pipeline_spec_from_dict():
    data = {
        "nodes": [
            {"id": "n1", "type": "dummy_source", "params": {}},
            {"id": "n2", "type": "dummy_output", "params": {}},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
    }
    spec = PipelineSpec(**data)
    assert len(spec.nodes) == 2
    assert len(spec.edges) == 1
    assert spec.edges[0].source == "n1"


def test_pipeline_spec_empty_is_allowed():
    spec = PipelineSpec(nodes=[], edges=[])
    assert spec.nodes == []
    assert spec.edges == []


def test_pipeline_result_shape():
    result = PipelineResult(
        node_results={"n1": [{"ticker": "005930"}]},
        terminal_node_ids=["n1"],
    )
    assert result.node_results["n1"] == [{"ticker": "005930"}]
    assert result.terminal_node_ids == ["n1"]


def test_validation_duplicate_node_id():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n1", type="dummy_output"),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Duplicate"):
        Pipeline(spec)


def test_validation_edge_source_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="ghost", target="n1")],
    )
    with pytest.raises(PipelineValidationError, match="source not found"):
        Pipeline(spec)


def test_validation_edge_target_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="n1", target="ghost")],
    )
    with pytest.raises(PipelineValidationError, match="target not found"):
        Pipeline(spec)


def test_validation_unknown_node_type():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="nonexistent")],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Unknown node type"):
        Pipeline(spec)


def test_validation_invalid_params():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_drop_rows", params={"keep_top_n": -5}),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Invalid params"):
        Pipeline(spec)


def test_validation_output_rejects_two_inputs():
    # Output 노드는 max_inputs=1; 두 source가 연결되면 검증 단계 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="c", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="a", target="c"),
            EdgeSpec(source="b", target="c"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="at most 1"):
        Pipeline(spec)


def test_validation_source_rejects_incoming_edges():
    # Source 노드는 min/max_inputs=0; incoming edge 있으면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
        ],
        edges=[EdgeSpec(source="a", target="b")],
    )
    with pytest.raises(PipelineValidationError, match="at most 0"):
        Pipeline(spec)


def test_validation_filter_rejects_zero_inputs():
    # Filter 노드는 min_inputs=1; incoming 없으면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n", type="dummy_drop_rows")],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="at least 1"):
        Pipeline(spec)


def test_validation_combine_rejects_single_input():
    # Combine 노드는 min_inputs=2; incoming 1개면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[EdgeSpec(source="src", target="cmb")],
    )
    with pytest.raises(PipelineValidationError, match="at least 2"):
        Pipeline(spec)


def test_validation_combine_pipeline_succeeds():
    # 두 source → 한 combine → output. multi-input 그래프 검증 통과.
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
            NodeSpec(id="out", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="a", target="cmb"),
            EdgeSpec(source="b", target="cmb"),
            EdgeSpec(source="cmb", target="out"),
        ],
    )
    Pipeline(spec)  # 예외 없음


def test_validation_cycle_detected():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_add_column"),
            NodeSpec(id="b", type="dummy_add_column"),
        ],
        edges=[
            EdgeSpec(source="a", target="b"),
            EdgeSpec(source="b", target="a"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="Cycle"):
        Pipeline(spec)


def test_validation_valid_linear_pipeline_succeeds():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    # 예외 발생 안 함
    Pipeline(spec)


def test_run_linear_pipeline_propagates_dataframe():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column", params={"column": "tagged", "value": 7}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()

    assert set(result.node_results.keys()) == {"n1", "n2", "n3"}
    assert result.terminal_node_ids == ["n3"]

    n1_rows = result.node_results["n1"]
    assert len(n1_rows) == 3
    assert "tagged" not in n1_rows[0]

    n2_rows = result.node_results["n2"]
    assert all(row["tagged"] == 7 for row in n2_rows)

    n3_rows = result.node_results["n3"]
    assert all(row["tagged"] == 7 for row in n3_rows)


def test_run_branch_pipeline_has_two_terminals():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="left", type="dummy_output"),
            NodeSpec(id="mid", type="dummy_add_column"),
            NodeSpec(id="right", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="left"),
            EdgeSpec(source="src", target="mid"),
            EdgeSpec(source="mid", target="right"),
        ],
    )
    result = Pipeline(spec).run()
    assert set(result.terminal_node_ids) == {"left", "right"}
    # 좌측 분기는 컬럼 추가 안 됨
    assert "score_dummy" not in result.node_results["left"][0]
    # 우측 분기는 컬럼 추가됨
    assert "score_dummy" in result.node_results["right"][0]


def test_run_propagates_node_execution_error():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_failing"),
        ],
        edges=[EdgeSpec(source="n1", target="n2")],
    )
    with pytest.raises(NodeExecutionError) as exc_info:
        Pipeline(spec).run()

    err = exc_info.value
    assert err.node_id == "n2"
    assert err.node_type == "dummy_failing"
    assert isinstance(err.cause, RuntimeError)
    assert "boom" in str(err.cause)


def test_run_filter_drops_rows():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()
    assert len(result.node_results["n1"]) == 3
    assert len(result.node_results["n2"]) == 1
    assert len(result.node_results["n3"]) == 1


def test_run_propagates_contract_error_with_node_id():
    # 베이스의 invariant 위반은 NodeContractError로 raise되고, Pipeline은 node_id를 보강해서 re-raise.
    _register_basic_dummies()

    class BadFilter(FilterNode):
        type_name = "bad_filter"
        display_name = "Bad Filter"
        Params = ParamsBase

        def _filter(
            self, df: pd.DataFrame, context: ExecutionContext
        ) -> pd.DataFrame:
            # 행을 늘림 → FilterNode invariant 위반
            return pd.concat([df, df], ignore_index=True)

    register_node(BadFilter)

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="bf", type="bad_filter"),
        ],
        edges=[EdgeSpec(source="n1", target="bf")],
    )
    with pytest.raises(NodeContractError) as exc_info:
        Pipeline(spec).run()

    err = exc_info.value
    assert err.node_id == "bf"
    assert err.type_name == "bad_filter"
    assert "row count" in err.message


def test_run_combine_pipeline_merges_two_inputs():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[
            EdgeSpec(source="a", target="cmb"),
            EdgeSpec(source="b", target="cmb"),
        ],
    )
    result = Pipeline(spec).run()
    # 두 source가 각자 3개 행 → concat 결과 6개
    assert len(result.node_results["cmb"]) == 6
    assert result.terminal_node_ids == ["cmb"]
