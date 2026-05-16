def test_get_nodes_lists_library(client):
    response = client.get("/nodes")
    assert response.status_code == 200
    entries = response.json()
    assert isinstance(entries, list)

    types = {e["type"] for e in entries}
    assert {
        "all_market_source",
        "market_cap_size_filter",
        "box_breakout_filter",
        "result_list",
    } <= types
    assert "kospi200_source" not in types
    assert "market_cap_top_n_filter" not in types

    # 각 엔트리에 메타 정보
    for e in entries:
        assert "category" in e
        assert "display_name" in e
        assert "params_schema" in e
        assert isinstance(e["params_schema"], dict)
