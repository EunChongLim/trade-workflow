import pytest

from swing_trader.nodes.errors import PipelineValidationError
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


def test_validation_multiple_inputs_rejected():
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
    with pytest.raises(PipelineValidationError, match="single input"):
        Pipeline(spec)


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
