import pytest

from swing_trader.nodes.errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineValidationError,
)


def test_pipeline_validation_error_is_exception():
    with pytest.raises(PipelineValidationError, match="bad graph"):
        raise PipelineValidationError("bad graph")


def test_node_execution_error_carries_context():
    cause = RuntimeError("boom")
    err = NodeExecutionError(node_id="n1", node_type="dummy", cause=cause)
    assert err.node_id == "n1"
    assert err.node_type == "dummy"
    assert err.cause is cause
    assert "n1" in str(err)
    assert "dummy" in str(err)
    assert "boom" in str(err)


def test_node_execution_error_is_exception():
    with pytest.raises(NodeExecutionError):
        raise NodeExecutionError(node_id="n2", node_type="x", cause=ValueError("v"))


def test_node_contract_error_without_node_id():
    err = NodeContractError(type_name="dummy_filter", message="row count grew")
    assert err.type_name == "dummy_filter"
    assert err.message == "row count grew"
    assert err.node_id is None
    rendered = str(err)
    assert "Node dummy_filter" in rendered
    assert "contract violated" in rendered
    assert "row count grew" in rendered


def test_node_contract_error_with_node_id():
    err = NodeContractError(
        type_name="dummy_filter", message="row count grew", node_id="n7"
    )
    assert err.node_id == "n7"
    rendered = str(err)
    assert "Node n7 (dummy_filter)" in rendered
    assert "row count grew" in rendered


def test_node_contract_error_is_exception():
    with pytest.raises(NodeContractError, match="contract violated"):
        raise NodeContractError(type_name="x", message="bad")
