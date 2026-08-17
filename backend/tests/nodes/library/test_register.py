from swing_trader.nodes.library import ALL_LIBRARY_NODES, register_all_nodes
from swing_trader.nodes.pipeline import BYPASS_FORBIDDEN_CATEGORIES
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
        "market_cap_size_filter",
        "box_breakout_filter",
        "result_list",
    }
    # KOSPI200/시총상위N 폐기 — 전체시장+시총규모 레시피로 대체 (ADR 0004 2026-05-17 재개정)
    assert "kospi200_source" not in type_names
    assert "market_cap_top_n_filter" not in type_names


def test_bypass_allowed_categories_are_single_input():
    """우회 허용 카테고리는 전부 단일 입력 — ``_bypass_node``의 암묵 계약.

    ``Pipeline._bypass_node``는 ``incoming[0]``만 통과시킨다. 그게 안전한 유일한
    근거가 "우회 허용 카테고리는 상류가 하나뿐"이라는 다른 파일의 사실이다.
    다입력 카테고리가 나중에 허용 목록에 들어오면 조용히 첫 상류만 흐르므로
    (에러도 안 나고 결과만 틀린다) 여기서 붙잡는다.
    """
    offenders = [
        (cls.type_name, cls.category.value, cls.max_inputs)
        for cls in ALL_LIBRARY_NODES
        if cls.category not in BYPASS_FORBIDDEN_CATEGORIES and cls.max_inputs != 1
    ]
    assert offenders == []
