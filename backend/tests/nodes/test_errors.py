import pytest

from swing_trader.nodes.errors import NodeExecutionError, PipelineValidationError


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
