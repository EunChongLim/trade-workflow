import pytest

from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    PipelineResult,
    PipelineSpec,
)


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
