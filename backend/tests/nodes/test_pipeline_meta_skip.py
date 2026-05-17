"""메타-전용 상류 노드의 top-level 실행 skip (ADR 0001 2026-05-17 추가).

메타 노드(`_extract_sub_spec`+`run_at`)는 자기 조상을 시점마다 재실행하며
부모 ``results[]``를 읽지 않는다. 그 조상이 메타에만 기여하면 top-level
1회 실행은 순수 낭비 → skip. 분기로 비-메타 종착점에 닿으면 유지(LIVE).
행위는 ``Pipeline.run`` 공개 결과로만 검증.
"""

from __future__ import annotations

import pytest

from typing import Any

from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    Pipeline,
    PipelineSpec,
)
from swing_trader.nodes.registry import clear_registry, register_node

from ._dummies import (
    DummyDropRows,
    DummyMeta,
    DummyOutput,
    DummySource,
)


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    for n in (DummySource, DummyDropRows, DummyOutput, DummyMeta):
        register_node(n)
    yield
    clear_registry()


def test_meta_only_upstream_is_skipped_at_toplevel_but_meta_reruns_it():
    # src → meta : src는 meta에만 기여 → top-level skip. meta는 sub-run으로
    # src를 재실행하므로 결과 정확성 불변.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="meta", type="dummy_meta"),
        ],
        edges=[EdgeSpec(source="src", target="meta")],
    )
    result = Pipeline(spec).run()

    assert "src" not in result.node_results  # top-level 실행 skip
    assert "meta" in result.node_results
    assert result.terminal_node_ids == ["meta"]
    meta_rows = result.node_results["meta"]
    # 메타가 skip된 src를 sub-run으로 재실행 → src 3종목 + via_meta 마커
    assert {r["ticker"] for r in meta_rows} == {"005930", "000660", "035420"}
    assert all(r["via_meta"] is True for r in meta_rows)


def test_branch_to_nonmeta_keeps_upstream_live_no_overprune():
    # src → flt → {meta, out}. flt가 비-메타 종착점(out)에도 기여 → flt·src는
    # LIVE로 유지(과-prune 금지, 거부안 ②). meta도 정상.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="dummy_drop_rows", params={"keep_top_n": 2}),
            NodeSpec(id="meta", type="dummy_meta"),
            NodeSpec(id="out", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="meta"),
            EdgeSpec(source="flt", target="out"),
        ],
    )
    result = Pipeline(spec).run()

    assert "src" in result.node_results  # LIVE — out 분기가 읽음
    assert "flt" in result.node_results
    assert "out" in result.node_results
    assert "meta" in result.node_results
    assert set(result.terminal_node_ids) == {"meta", "out"}
    assert len(result.node_results["flt"]) == 2  # keep_top_n=2 실제 실행됨


def test_transitive_cut_chain_skips_upstream_meta_is_cut():
    # src → flt → meta → out. out은 meta(=cut) 너머라 flt/src로 liveness
    # 역전파 안 됨 → flt·src skip. meta·out은 실행, out은 meta 결과 받음.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="dummy_drop_rows", params={"keep_top_n": 2}),
            NodeSpec(id="meta", type="dummy_meta"),
            NodeSpec(id="out", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="meta"),
            EdgeSpec(source="meta", target="out"),
        ],
    )
    result = Pipeline(spec).run()

    assert "src" not in result.node_results  # 메타 cut 너머 → skip
    assert "flt" not in result.node_results
    assert "meta" in result.node_results
    assert "out" in result.node_results
    assert result.terminal_node_ids == ["out"]
    # out은 meta passthrough → meta가 sub-run(src→flt, keep_top_n=2)
    # 재실행한 상위 2종목 결과 보존
    out_rows = result.node_results["out"]
    assert {r["ticker"] for r in out_rows} == {"005930", "000660"}
    assert all(r["via_meta"] is True for r in out_rows)


def test_skipped_node_emits_skipped_event_no_started_finished():
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="meta", type="dummy_meta"),
        ],
        edges=[EdgeSpec(source="src", target="meta")],
    )
    events: list[dict[str, Any]] = []
    Pipeline(spec).run_with_progress(progress_callback=events.append)

    by_type_node = {(e["type"], e["node_id"]) for e in events if "node_id" in e}
    # skip된 src: skipped 이벤트 1개, started/finished 없음
    assert ("skipped", "src") in by_type_node
    assert ("started", "src") not in by_type_node
    assert ("finished", "src") not in by_type_node
    # meta는 정상 실행 이벤트
    assert ("started", "meta") in by_type_node
    assert ("finished", "meta") in by_type_node
    assert ("skipped", "meta") not in by_type_node
