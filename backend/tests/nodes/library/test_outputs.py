import pandas as pd

from swing_trader.nodes.base import ExecutionContext, NodeCategory, ParamsBase
from swing_trader.nodes.library.outputs import ResultListOutputNode


def test_result_list_metadata():
    assert ResultListOutputNode.category == NodeCategory.OUTPUT
    assert ResultListOutputNode.type_name == "result_list"


def test_result_list_passes_through():
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    out = ResultListOutputNode(ParamsBase()).run([df], ExecutionContext())
    assert out is df
