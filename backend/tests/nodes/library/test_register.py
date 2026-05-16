from swing_trader.nodes.library import ALL_LIBRARY_NODES, register_all_nodes
from swing_trader.nodes.registry import list_nodes


def test_register_all_nodes_publishes_library():
    register_all_nodes()
    entries = list_nodes()
    type_names = {e["type"] for e in entries}
    assert type_names == {cls.type_name for cls in ALL_LIBRARY_NODES}


def test_all_library_nodes_contains_core_building_blocks():
    type_names = {cls.type_name for cls in ALL_LIBRARY_NODES}
    assert type_names >= {
        "all_market_source",
        "market_cap_top_n_filter",
        "box_breakout_filter",
        "result_list",
    }
    # KOSPI200 노드는 폐기 — 전체시장+시총상위N 레시피로 대체 (ADR 0004 2026-05-17 개정)
    assert "kospi200_source" not in type_names
