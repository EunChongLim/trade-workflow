"""노드 우회(bypass) — `disabled` 노드는 상류를 그대로 통과시킨다.

.scratch/product-benchmark/issues/07. 이 저장소의 검증 이력이 전부 "이 층을
빼면 어떻게 되나"였다 — bypass는 UX 편의가 아니라 **통제 변인 관리**다
("정확히 한 비트만 다른 두 스펙"을 기계가 보장).

계약 3가지를 여기서 고정한다:
  1. 하위호환 — `disabled` 기본 False. 필드 없는 옛 스펙이 그대로 로드된다.
  2. pass-through — 단일 입력 DataFrame을 하류로 그대로 넘긴다.
  3. **데이터 소스 무호출** — 우회 노드는 KIS/DataSource를 건드리지 않는다
     (호출 절감은 부수 효과가 아니라 계약).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import pytest

from swing_trader.nodes.base import (
    ExecutionContext,
    FilterNode,
    ParamsBase,
)
from swing_trader.nodes.errors import PipelineValidationError
from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    Pipeline,
    PipelineSpec,
    forbidden_bypass_nodes,
)
from swing_trader.nodes.registry import clear_registry, register_node

from ._dummies import (
    DummyAddColumn,
    DummyCombine,
    DummyDropRows,
    DummyMeta,
    DummyOutput,
    DummySource,
    DummySourceB,
)


class _RecordingDataSource:
    """DataSource 접촉 계측용 — 우회 노드가 건드리면 카운터가 오른다."""

    def __init__(self) -> None:
        self.ohlcv_calls: list[list[str]] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.ohlcv_calls.append(list(tickers))
        return pd.DataFrame()


class DataHungryFilter(FilterNode):
    """실행되면 반드시 DataSource를 때리는 필터 — 무호출 계약의 리트머스."""

    type_name = "data_hungry_filter"
    display_name = "Data Hungry Filter"
    Params = ParamsBase

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        assert context.data_source is not None
        context.data_source.get_ohlcv(
            df["ticker"].tolist(), context.now(), context.now()
        )
        return df.head(1).copy()


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    for n in (
        DummySource,
        DummySourceB,
        DummyAddColumn,
        DummyDropRows,
        DummyOutput,
        DummyCombine,
        DummyMeta,
        DataHungryFilter,
    ):
        register_node(n)
    yield
    clear_registry()


# ── A. 스펙 모델 하위호환 ────────────────────────────────────────────


def test_node_spec_disabled_defaults_to_false():
    assert NodeSpec(id="n1", type="dummy_source").disabled is False


def test_legacy_spec_without_disabled_field_loads_unchanged():
    # 기존 저장 워크스페이스·런 스냅샷 = disabled 키가 아예 없는 JSON.
    legacy = {
        "nodes": [
            {"id": "src", "type": "dummy_source", "params": {}},
            {"id": "flt", "type": "dummy_drop_rows", "params": {"keep_top_n": 2}},
        ],
        "edges": [{"source": "src", "target": "flt"}],
    }
    spec = PipelineSpec.model_validate(legacy)
    assert [n.disabled for n in spec.nodes] == [False, False]
    # 실행 결과도 옛 동작 그대로 (keep_top_n=2 실제 적용)
    result = Pipeline(spec).run()
    assert len(result.node_results["flt"]) == 2


def test_disabled_round_trips_through_model_dump():
    # 런 스냅샷(run_history는 model_dump(mode="json"))에 그대로 실려야
    # 이슈 08의 스펙 diff가 「활성 → 우회」로 읽는다.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="dummy_drop_rows", disabled=True),
        ],
        edges=[EdgeSpec(source="src", target="flt")],
    )
    dumped = spec.model_dump(mode="json")
    assert [n["disabled"] for n in dumped["nodes"]] == [False, True]
    assert PipelineSpec.model_validate(dumped).nodes[1].disabled is True


# ── B. 실행기 pass-through ───────────────────────────────────────────


def test_disabled_filter_passes_upstream_through_unchanged():
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(
                id="flt",
                type="dummy_drop_rows",
                params={"keep_top_n": 1},
                disabled=True,
            ),
            NodeSpec(id="out", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="out"),
        ],
    )
    result = Pipeline(spec).run()

    # keep_top_n=1이 적용됐다면 1건. 우회라 상류 3건이 그대로 내려간다.
    assert len(result.node_results["flt"]) == 3
    assert len(result.node_results["out"]) == 3
    assert result.node_results["flt"] == result.node_results["src"]


def test_chained_bypass_passes_through_both_layers():
    # 층 둘을 연달아 빼도 상류가 끝까지 내려간다 (A/B에서 흔한 조합).
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(
                id="f1", type="dummy_drop_rows", params={"keep_top_n": 1}, disabled=True
            ),
            NodeSpec(
                id="f2", type="dummy_drop_rows", params={"keep_top_n": 2}, disabled=True
            ),
        ],
        edges=[
            EdgeSpec(source="src", target="f1"),
            EdgeSpec(source="f1", target="f2"),
        ],
    )
    result = Pipeline(spec).run()
    assert len(result.node_results["f2"]) == 3


def test_disabled_score_node_does_not_add_its_column():
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(
                id="sc",
                type="dummy_add_column",
                params={"column": "score_x", "value": 3.0},
                disabled=True,
            ),
        ],
        edges=[EdgeSpec(source="src", target="sc")],
    )
    result = Pipeline(spec).run()
    assert all("score_x" not in row for row in result.node_results["sc"])


def test_only_bypassed_layer_differs_between_two_specs():
    """통제 변인 관리의 핵심 — 한 비트(disabled)만 바꾼 두 스펙의 대조."""
    nodes_on = [
        NodeSpec(id="src", type="dummy_source"),
        NodeSpec(id="flt", type="dummy_drop_rows", params={"keep_top_n": 1}),
    ]
    edges = [EdgeSpec(source="src", target="flt")]
    on = Pipeline(PipelineSpec(nodes=nodes_on, edges=edges)).run()
    nodes_off = [
        nodes_on[0],
        NodeSpec(
            id="flt",
            type="dummy_drop_rows",
            params={"keep_top_n": 1},
            disabled=True,
        ),
    ]
    off = Pipeline(PipelineSpec(nodes=nodes_off, edges=edges)).run()

    assert len(on.node_results["flt"]) == 1
    assert len(off.node_results["flt"]) == 3


def test_disabled_node_reports_skipped_event_with_reason_bypassed():
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="dummy_drop_rows", disabled=True),
        ],
        edges=[EdgeSpec(source="src", target="flt")],
    )
    events: list[dict[str, Any]] = []
    Pipeline(spec).run_with_progress(progress_callback=events.append)

    skipped = [e for e in events if e["type"] == "skipped"]
    assert skipped == [{"type": "skipped", "node_id": "flt", "reason": "bypassed"}]
    assert not [
        e
        for e in events
        if e.get("node_id") == "flt" and e["type"] in ("started", "finished")
    ]


def test_meta_only_skip_carries_distinct_reason():
    # 메타-전용 상류 skip과 우회는 같은 이벤트 타입이지만 사유로 구분된다.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="meta", type="dummy_meta"),
        ],
        edges=[EdgeSpec(source="src", target="meta")],
    )
    events: list[dict[str, Any]] = []
    Pipeline(spec).run_with_progress(progress_callback=events.append)

    skipped = [e for e in events if e["type"] == "skipped"]
    assert skipped == [{"type": "skipped", "node_id": "src", "reason": "meta_only"}]


# ── B-2. 데이터 소스 무호출 계약 ─────────────────────────────────────


def test_disabled_node_never_touches_the_data_source():
    ds = _RecordingDataSource()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="data_hungry_filter", disabled=True),
        ],
        edges=[EdgeSpec(source="src", target="flt")],
    )
    result = Pipeline(spec).run(ExecutionContext(data_source=ds))

    assert ds.ohlcv_calls == []  # KIS 호출 절감은 계약
    assert len(result.node_results["flt"]) == 3  # 그래도 통과는 된다


def test_enabled_control_does_touch_the_data_source():
    # 위 테스트가 "노드가 원래 안 부른다"로 통과하는 위양성이 아님을 고정.
    ds = _RecordingDataSource()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="data_hungry_filter"),
        ],
        edges=[EdgeSpec(source="src", target="flt")],
    )
    Pipeline(spec).run(ExecutionContext(data_source=ds))
    assert len(ds.ohlcv_calls) == 1


def test_bypass_holds_inside_meta_sub_pipeline():
    # 메타 노드는 시점마다 상류 sub-pipeline을 재실행한다 — 우회는 거기서도
    # 유지되어야 하고(층 빼기의 실제 무대가 백테스트), 소스 호출도 0이어야 한다.
    ds = _RecordingDataSource()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="flt", type="data_hungry_filter", disabled=True),
            NodeSpec(id="meta", type="dummy_meta"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="meta"),
        ],
    )
    result = Pipeline(spec).run(ExecutionContext(data_source=ds))

    assert ds.ohlcv_calls == []
    assert len(result.node_results["meta"]) == 3


# ── B-3. 우회 금지 카테고리 ──────────────────────────────────────────


@pytest.mark.parametrize(
    "spec",
    [
        pytest.param(
            PipelineSpec(
                nodes=[NodeSpec(id="src", type="dummy_source", disabled=True)],
                edges=[],
            ),
            id="source",
        ),
        pytest.param(
            PipelineSpec(
                nodes=[
                    NodeSpec(id="a", type="dummy_source"),
                    NodeSpec(id="b", type="dummy_source_b"),
                    NodeSpec(id="cmb", type="dummy_combine", disabled=True),
                ],
                edges=[
                    EdgeSpec(source="a", target="cmb"),
                    EdgeSpec(source="b", target="cmb"),
                ],
            ),
            id="combine",
        ),
        pytest.param(
            PipelineSpec(
                nodes=[
                    NodeSpec(id="src", type="dummy_source"),
                    NodeSpec(id="meta", type="dummy_meta", disabled=True),
                ],
                edges=[EdgeSpec(source="src", target="meta")],
            ),
            id="meta",
        ),
    ],
)
def test_forbidden_categories_cannot_be_bypassed(spec: PipelineSpec):
    with pytest.raises(PipelineValidationError) as e:
        Pipeline(spec)
    # 어느 노드가 문제인지 메시지에 있어야 한다
    assert any(n.id in str(e.value) for n in spec.nodes if n.disabled)


def test_forbidden_bypass_nodes_lists_offenders_with_category():
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source", disabled=True),
            NodeSpec(id="flt", type="dummy_drop_rows", disabled=True),
        ],
        edges=[EdgeSpec(source="src", target="flt")],
    )
    offenders = forbidden_bypass_nodes(spec)
    assert [(o.node_id, o.category) for o in offenders] == [("src", "source")]


def test_unknown_node_type_is_left_to_existing_validation():
    # 미등록 타입은 우회 검사가 삼키지 말고 기존 "Unknown node type"으로.
    spec = PipelineSpec(
        nodes=[NodeSpec(id="x", type="no_such_node", disabled=True)], edges=[]
    )
    assert forbidden_bypass_nodes(spec) == []
    with pytest.raises(PipelineValidationError, match="Unknown node type"):
        Pipeline(spec)
