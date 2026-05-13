import pandas as pd
import pytest
from pydantic import ValidationError

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase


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


def test_node_is_abstract():
    # 추상 메서드 run을 구현하지 않으면 인스턴스화 불가
    class IncompleteNode(Node):
        type_name = "incomplete"
        category = NodeCategory.FILTER
        display_name = "Incomplete"

    with pytest.raises(TypeError):
        IncompleteNode(ParamsBase())


def test_node_subclass_can_be_instantiated_and_run():
    class TrivialNode(Node):
        type_name = "trivial"
        category = NodeCategory.FILTER
        display_name = "Trivial"
        Params = ParamsBase

        def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
            return df if df is not None else pd.DataFrame()

    node = TrivialNode(ParamsBase())
    out = node.run(pd.DataFrame({"ticker": ["005930"]}))
    assert list(out["ticker"]) == ["005930"]

    out_none = node.run(None)
    assert out_none.empty
