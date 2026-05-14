import pandas as pd
import pytest
from pydantic import ValidationError

from swing_trader.nodes.base import (
    MetaNode,
    Node,
    NodeCategory,
    ParamsBase,
    RegularNode,
    SourceNode,
)
from swing_trader.nodes.errors import NodeContractError


def test_node_category_values():
    assert NodeCategory.SOURCE.value == "source"
    assert NodeCategory.FILTER.value == "filter"
    assert NodeCategory.SCORE.value == "score"
    assert NodeCategory.COMBINE.value == "combine"
    assert NodeCategory.OUTPUT.value == "output"


def test_params_base_rejects_unknown_keys():
    class MyParams(ParamsBase):
        foo: int = 5

    MyParams(foo=10)  # ok
    with pytest.raises(ValidationError):
        MyParams(foo=10, bar=1)  # extra key rejected


def test_regular_node_requires_run_implementation():
    # RegularNode를 상속만 하고 run을 구현하지 않으면 인스턴스화 불가
    class IncompleteRegular(RegularNode):
        type_name = "incomplete"
        category = NodeCategory.FILTER
        display_name = "Incomplete"

    with pytest.raises(TypeError):
        IncompleteRegular(ParamsBase())


def test_regular_node_subclass_can_be_instantiated_and_run():
    class TrivialRegular(RegularNode):
        type_name = "trivial_regular"
        category = NodeCategory.FILTER
        display_name = "Trivial Regular"
        Params = ParamsBase

        def run(self, inputs: list[pd.DataFrame]) -> pd.DataFrame:
            return inputs[0] if inputs else pd.DataFrame()

    node = TrivialRegular(ParamsBase())
    out = node.run([pd.DataFrame({"ticker": ["005930"]})])
    assert list(out["ticker"]) == ["005930"]


def test_meta_node_is_abstract_marker_under_node():
    # MetaNode는 현 시점에서 marker class (Phase 2 구체화 예정).
    # Node의 자식이며 RegularNode와 형제이다.
    assert issubclass(MetaNode, Node)
    assert not issubclass(MetaNode, RegularNode)
    assert not issubclass(RegularNode, MetaNode)


# ─────────────────────────────────────────────────────────────────────
# SourceNode
# ─────────────────────────────────────────────────────────────────────


def test_source_node_fixes_category_and_input_arity():
    assert SourceNode.category == NodeCategory.SOURCE
    assert SourceNode.min_inputs == 0
    assert SourceNode.max_inputs == 0


def test_source_node_run_returns_produce_output_when_no_inputs():
    class MySource(SourceNode):
        type_name = "my_source"
        display_name = "My Source"

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    out = MySource(ParamsBase()).run([])
    assert list(out["ticker"]) == ["005930"]
    assert list(out["name"]) == ["삼성전자"]


def test_source_node_rejects_non_empty_inputs():
    class MySource(SourceNode):
        type_name = "my_source"
        display_name = "My Source"

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930"}])

    node = MySource(ParamsBase())
    with pytest.raises(NodeContractError) as exc_info:
        node.run([pd.DataFrame()])
    assert exc_info.value.type_name == "my_source"
    assert "0 inputs" in exc_info.value.message


def test_source_node_output_must_have_ticker_column():
    class BadSource(SourceNode):
        type_name = "bad_source"
        display_name = "Bad Source"

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"name": "삼성전자"}])

    with pytest.raises(NodeContractError) as exc_info:
        BadSource(ParamsBase()).run([])
    assert "ticker" in exc_info.value.message
