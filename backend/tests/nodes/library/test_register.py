from swing_trader.nodes.library import ALL_LIBRARY_NODES, register_all_nodes
from swing_trader.nodes.registry import list_nodes


def test_register_all_nodes_publishes_library():
    register_all_nodes()
    entries = list_nodes()
    type_names = {e["type"] for e in entries}
    assert type_names == {cls.type_name for cls in ALL_LIBRARY_NODES}


def test_all_library_nodes_contains_mvp0_three():
    type_names = {cls.type_name for cls in ALL_LIBRARY_NODES}
    assert type_names >= {"kospi200_source", "box_breakout_filter", "result_list"}
