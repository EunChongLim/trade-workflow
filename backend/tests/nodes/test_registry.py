import pytest

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase
from swing_trader.nodes.registry import (
    clear_registry,
    get_node_class,
    list_nodes,
    register_node,
)

from ._dummies import DummyAddColumn, DummyOutput, DummySource


def test_register_and_get():
    register_node(DummySource)
    assert get_node_class("dummy_source") is DummySource


def test_get_unknown_raises():
    with pytest.raises(KeyError, match="dummy_source"):
        get_node_class("dummy_source")


def test_duplicate_registration_rejected():
    register_node(DummySource)
    with pytest.raises(ValueError, match="Duplicate"):
        register_node(DummySource)


def test_empty_type_name_rejected():
    class NoTypeName(Node):
        type_name = ""
        category = NodeCategory.FILTER
        display_name = "Bad"
        Params = ParamsBase

        def run(self, df):
            return df

    with pytest.raises(ValueError, match="type_name"):
        register_node(NoTypeName)


def test_list_nodes_returns_metadata_and_schema():
    register_node(DummySource)
    register_node(DummyAddColumn)
    items = list_nodes()
    types = {item["type"] for item in items}
    assert types == {"dummy_source", "dummy_add_column"}
    for item in items:
        assert "category" in item
        assert "display_name" in item
        assert "params_schema" in item
        # Pydantic v2 model_json_schema 는 dict 반환
        assert isinstance(item["params_schema"], dict)


def test_clear_registry_empties_state():
    register_node(DummyOutput)
    clear_registry()
    assert list_nodes() == []
