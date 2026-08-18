import threading
import time

import pandas as pd
import pytest

from swing_trader.nodes.base import (
    ExecutionContext,
    FilterNode,
    ParamsBase,
    ScoreNode,
)
from swing_trader.nodes.errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineCancelledError,
    PipelineValidationError,
)
from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    Pipeline,
    PipelineResult,
    PipelineSpec,
)
from swing_trader.nodes.registry import register_node

from ._dummies import (
    DummyAddColumn,
    DummyCombine,
    DummyDropRows,
    DummyFailing,
    DummyOutput,
    DummySource,
)


def _register_basic_dummies():
    register_node(DummySource)
    register_node(DummyAddColumn)
    register_node(DummyDropRows)
    register_node(DummyOutput)
    register_node(DummyCombine)
    register_node(DummyFailing)


def test_node_spec_parse_minimal():
    node = NodeSpec(id="n1", type="dummy_source")
    assert node.id == "n1"
    assert node.type == "dummy_source"
    assert node.params == {}


def test_node_spec_parse_with_params():
    node = NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1})
    assert node.params == {"keep_top_n": 1}


def test_node_spec_rejects_empty_id():
    with pytest.raises(Exception):
        NodeSpec(id="", type="x")


def test_edge_spec_parse():
    edge = EdgeSpec(source="a", target="b")
    assert edge.source == "a"
    assert edge.target == "b"


def test_pipeline_spec_from_dict():
    data = {
        "nodes": [
            {"id": "n1", "type": "dummy_source", "params": {}},
            {"id": "n2", "type": "dummy_output", "params": {}},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
    }
    spec = PipelineSpec(**data)
    assert len(spec.nodes) == 2
    assert len(spec.edges) == 1
    assert spec.edges[0].source == "n1"


def test_pipeline_spec_empty_is_allowed():
    spec = PipelineSpec(nodes=[], edges=[])
    assert spec.nodes == []
    assert spec.edges == []


def test_pipeline_result_shape():
    result = PipelineResult(
        node_results={"n1": [{"ticker": "005930"}]},
        terminal_node_ids=["n1"],
    )
    assert result.node_results["n1"] == [{"ticker": "005930"}]
    assert result.terminal_node_ids == ["n1"]


def test_validation_duplicate_node_id():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n1", type="dummy_output"),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Duplicate"):
        Pipeline(spec)


def test_validation_edge_source_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="ghost", target="n1")],
    )
    with pytest.raises(PipelineValidationError, match="source not found"):
        Pipeline(spec)


def test_validation_edge_target_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="n1", target="ghost")],
    )
    with pytest.raises(PipelineValidationError, match="target not found"):
        Pipeline(spec)


def test_validation_unknown_node_type():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="nonexistent")],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Unknown node type"):
        Pipeline(spec)


def test_validation_invalid_params():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_drop_rows", params={"keep_top_n": -5}),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError) as excinfo:
        Pipeline(spec)
    message = str(excinfo.value)
    # 사람이 읽을 한 줄이어야 한다 — 노드 식별 + 필드 + 사유.
    assert "n1 (dummy_drop_rows) 파라미터 오류:" in message
    assert "keep_top_n" in message
    # pydantic 원본 덤프(입력값 dict·문서 URL)가 새어 나오면 안 된다.
    assert "errors.pydantic.dev" not in message
    assert "input_value" not in message


def test_validation_output_rejects_two_inputs():
    # Output 노드는 max_inputs=1; 두 source가 연결되면 검증 단계 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="c", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="a", target="c"),
            EdgeSpec(source="b", target="c"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="at most 1"):
        Pipeline(spec)


def test_validation_source_rejects_incoming_edges():
    # Source 노드는 min/max_inputs=0; incoming edge 있으면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
        ],
        edges=[EdgeSpec(source="a", target="b")],
    )
    with pytest.raises(PipelineValidationError, match="at most 0"):
        Pipeline(spec)


def test_validation_filter_rejects_zero_inputs():
    # Filter 노드는 min_inputs=1; incoming 없으면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n", type="dummy_drop_rows")],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="at least 1"):
        Pipeline(spec)


def test_validation_combine_rejects_single_input():
    # Combine 노드는 min_inputs=2; incoming 1개면 실패
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[EdgeSpec(source="src", target="cmb")],
    )
    with pytest.raises(PipelineValidationError, match="at least 2"):
        Pipeline(spec)


def test_validation_combine_pipeline_succeeds():
    # 두 source → 한 combine → output. multi-input 그래프 검증 통과.
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
            NodeSpec(id="out", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="a", target="cmb"),
            EdgeSpec(source="b", target="cmb"),
            EdgeSpec(source="cmb", target="out"),
        ],
    )
    Pipeline(spec)  # 예외 없음


def test_validation_cycle_detected():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_add_column"),
            NodeSpec(id="b", type="dummy_add_column"),
        ],
        edges=[
            EdgeSpec(source="a", target="b"),
            EdgeSpec(source="b", target="a"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="Cycle"):
        Pipeline(spec)


def test_validation_valid_linear_pipeline_succeeds():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    # 예외 발생 안 함
    Pipeline(spec)


def test_run_linear_pipeline_propagates_dataframe():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column", params={"column": "tagged", "value": 7}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()

    assert set(result.node_results.keys()) == {"n1", "n2", "n3"}
    assert result.terminal_node_ids == ["n3"]

    n1_rows = result.node_results["n1"]
    assert len(n1_rows) == 3
    assert "tagged" not in n1_rows[0]

    n2_rows = result.node_results["n2"]
    assert all(row["tagged"] == 7 for row in n2_rows)

    n3_rows = result.node_results["n3"]
    assert all(row["tagged"] == 7 for row in n3_rows)


def test_run_branch_pipeline_has_two_terminals():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="left", type="dummy_output"),
            NodeSpec(id="mid", type="dummy_add_column"),
            NodeSpec(id="right", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="left"),
            EdgeSpec(source="src", target="mid"),
            EdgeSpec(source="mid", target="right"),
        ],
    )
    result = Pipeline(spec).run()
    assert set(result.terminal_node_ids) == {"left", "right"}
    # 좌측 분기는 컬럼 추가 안 됨
    assert "score_dummy" not in result.node_results["left"][0]
    # 우측 분기는 컬럼 추가됨
    assert "score_dummy" in result.node_results["right"][0]


def test_run_propagates_node_execution_error():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_failing"),
        ],
        edges=[EdgeSpec(source="n1", target="n2")],
    )
    with pytest.raises(NodeExecutionError) as exc_info:
        Pipeline(spec).run()

    err = exc_info.value
    assert err.node_id == "n2"
    assert err.node_type == "dummy_failing"
    assert isinstance(err.cause, RuntimeError)
    assert "boom" in str(err.cause)


def test_run_filter_drops_rows():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()
    assert len(result.node_results["n1"]) == 3
    assert len(result.node_results["n2"]) == 1
    assert len(result.node_results["n3"]) == 1


def test_run_propagates_contract_error_with_node_id():
    # 베이스의 invariant 위반은 NodeContractError로 raise되고, Pipeline은 node_id를 보강해서 re-raise.
    _register_basic_dummies()

    class BadFilter(FilterNode):
        type_name = "bad_filter"
        display_name = "Bad Filter"
        Params = ParamsBase

        def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
            # 행을 늘림 → FilterNode invariant 위반
            return pd.concat([df, df], ignore_index=True)

    register_node(BadFilter)

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="bf", type="bad_filter"),
        ],
        edges=[EdgeSpec(source="n1", target="bf")],
    )
    with pytest.raises(NodeContractError) as exc_info:
        Pipeline(spec).run()

    err = exc_info.value
    assert err.node_id == "bf"
    assert err.type_name == "bad_filter"
    assert "row count" in err.message


def test_run_combine_pipeline_merges_two_inputs():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[
            EdgeSpec(source="a", target="cmb"),
            EdgeSpec(source="b", target="cmb"),
        ],
    )
    result = Pipeline(spec).run()
    # 두 source가 각자 3개 행 → concat 결과 6개
    assert len(result.node_results["cmb"]) == 6
    assert result.terminal_node_ids == ["cmb"]


# ─────────────────────────────────────────────────────────────────────
# run_with_progress — 노드 시작/완료 콜백 + 협력적 중단
# ─────────────────────────────────────────────────────────────────────


def test_run_with_progress_emits_started_and_finished_for_each_node():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    events: list[dict] = []

    Pipeline(spec).run_with_progress(progress_callback=events.append)

    types_by_node: dict[str, list[str]] = {}
    for e in events:
        types_by_node.setdefault(e["node_id"], []).append(e["type"])

    for nid in ("n1", "n2", "n3"):
        assert types_by_node[nid] == ["started", "finished"], (
            f"{nid} should have started→finished, got {types_by_node[nid]}"
        )
    # 위상 정렬 순으로 started 발행
    started_order = [e["node_id"] for e in events if e["type"] == "started"]
    assert started_order == ["n1", "n2", "n3"]


def test_finished_event_carries_node_result_rows():
    """실행 중 완료 노드 결과를 보려면 finished 이벤트에 그 노드 rows가 실려야 함."""
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
        ],
        edges=[EdgeSpec(source="n1", target="n2")],
    )
    events: list[dict] = []
    result = Pipeline(spec).run_with_progress(progress_callback=events.append)

    finished = {e["node_id"]: e for e in events if e["type"] == "finished"}
    # finished의 rows == 최종 결과의 그 노드 node_results (실행 중 미리보기용)
    assert finished["n1"]["rows"] == result.node_results["n1"]
    assert finished["n2"]["rows"] == result.node_results["n2"]
    # DummySource는 3종목 → n1 rows 3건
    assert len(finished["n1"]["rows"]) == 3


class _ConcurrencyProbe:
    """프로브 노드들이 공유하는 동시 실행 관측 상태 (테스트마다 reset)."""

    lock = threading.Lock()
    active = 0
    max_concurrent = 0

    @classmethod
    def reset(cls) -> None:
        cls.active = 0
        cls.max_concurrent = 0


class ProbeScore(ScoreNode):
    type_name = "probe_score"
    display_name = "Probe"
    Params = ParamsBase

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        with _ConcurrencyProbe.lock:
            _ConcurrencyProbe.active += 1
            _ConcurrencyProbe.max_concurrent = max(
                _ConcurrencyProbe.max_concurrent, _ConcurrencyProbe.active
            )
        time.sleep(0.05)  # 겹칠 시간 창
        with _ConcurrencyProbe.lock:
            _ConcurrencyProbe.active -= 1
        return df.copy()


def test_independent_sibling_nodes_run_concurrently():
    """source → 독립 프로브 3개 → combine: 형제들이 동시 실행돼야 함."""
    _register_basic_dummies()
    register_node(ProbeScore)
    _ConcurrencyProbe.reset()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="a", type="probe_score"),
            NodeSpec(id="b", type="probe_score"),
            NodeSpec(id="c", type="probe_score"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[
            EdgeSpec(source="src", target="a"),
            EdgeSpec(source="src", target="b"),
            EdgeSpec(source="src", target="c"),
            EdgeSpec(source="a", target="cmb"),
            EdgeSpec(source="b", target="cmb"),
            EdgeSpec(source="c", target="cmb"),
        ],
    )
    Pipeline(spec).run()
    assert _ConcurrencyProbe.max_concurrent >= 2, (
        f"독립 형제가 순차 실행됨 (max_concurrent={_ConcurrencyProbe.max_concurrent})"
    )


def test_chained_nodes_stay_serial():
    """의존 사슬은 동시 실행 불가 — max_concurrent == 1."""
    _register_basic_dummies()
    register_node(ProbeScore)
    _ConcurrencyProbe.reset()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="a", type="probe_score"),
            NodeSpec(id="b", type="probe_score"),
        ],
        edges=[
            EdgeSpec(source="src", target="a"),
            EdgeSpec(source="a", target="b"),
        ],
    )
    Pipeline(spec).run()
    assert _ConcurrencyProbe.max_concurrent == 1


class ProgressEmitScore(ScoreNode):
    """run 중 report_progress를 호출하는 프로브 (DataSource가 하는 일을 모사)."""

    type_name = "progress_emit_score"
    display_name = "ProgressEmit"
    Params = ParamsBase

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        from swing_trader.nodes.progress import report_progress

        for i in range(1, 4):
            report_progress(i, 3, label="종목")
        return df.copy()


def test_pipeline_emits_node_progress_tagged_with_node():
    """노드 실행 중 report_progress → node_progress 이벤트(node_id 태깅, 처음+끝)."""
    _register_basic_dummies()
    register_node(ProgressEmitScore)
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="p", type="progress_emit_score"),
        ],
        edges=[EdgeSpec(source="src", target="p")],
    )
    events: list[dict] = []
    Pipeline(spec).run_with_progress(progress_callback=events.append)

    np_events = [e for e in events if e["type"] == "node_progress"]
    assert np_events, "node_progress 이벤트 없음"
    assert all(e["node_id"] == "p" for e in np_events)  # 올바른 노드로 귀속
    dones = [e["done"] for e in np_events]
    assert 1 in dones  # 처음(first) 항상
    assert 3 in dones  # 끝(done==total) 항상
    assert all(e["total"] == 3 for e in np_events)


def test_concurrent_level_propagates_sibling_failure():
    """동시 실행 레벨에서 형제 하나가 실패하면 run 전체가 에러로 끝나고
    그 노드의 error 이벤트가 발행돼야 한다."""
    _register_basic_dummies()
    register_node(ProbeScore)
    _ConcurrencyProbe.reset()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="ok", type="probe_score"),
            NodeSpec(id="boom", type="dummy_failing"),
            NodeSpec(id="cmb", type="dummy_combine"),
        ],
        edges=[
            EdgeSpec(source="src", target="ok"),
            EdgeSpec(source="src", target="boom"),
            EdgeSpec(source="ok", target="cmb"),
            EdgeSpec(source="boom", target="cmb"),
        ],
    )
    events: list[dict] = []
    with pytest.raises(NodeExecutionError):
        Pipeline(spec).run_with_progress(progress_callback=events.append)

    err_events = [e for e in events if e["type"] == "error"]
    assert any(e["node_id"] == "boom" for e in err_events)


def test_run_with_progress_emits_error_event_on_node_failure():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="boom", type="dummy_failing"),
        ],
        edges=[EdgeSpec(source="src", target="boom")],
    )
    events: list[dict] = []

    with pytest.raises(NodeExecutionError):
        Pipeline(spec).run_with_progress(progress_callback=events.append)

    last = events[-1]
    assert last["type"] == "error"
    assert last["node_id"] == "boom"
    assert "boom" in last.get("message", "")


class CancelMidLoopScore(ScoreNode):
    """run 중 report_progress 루프를 도는 노드 — DataSource 종목 루프를 모사.

    _execute_node가 sink에 context.cancel_event를 묶으면, report_progress가
    이미 있는 이 루프는 호출부 추가 없이 PipelineCancelledError로 중단된다.
    """

    type_name = "cancel_mid_loop_score"
    display_name = "CancelMidLoop"
    Params = ParamsBase

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        from swing_trader.nodes.progress import report_progress

        for i in range(1, 1001):
            report_progress(i, 1000, label="종목")
        return df.copy()


def test_node_loop_cancelled_via_sink_bound_cancel_event():
    """노드 ds 루프(report_progress)가 context.cancel_event로 즉시 중단되고
    그 노드의 cancelled 이벤트가 발행된다 — 노드 간 게이트가 아닌 루프 내부."""
    _register_basic_dummies()
    register_node(CancelMidLoopScore)
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="loop", type="cancel_mid_loop_score"),
        ],
        edges=[EdgeSpec(source="src", target="loop")],
    )
    cancel_event = threading.Event()
    events: list[dict] = []

    def cb(e: dict) -> None:
        events.append(e)
        # loop 노드의 첫 node_progress가 보이면 즉시 cancel
        if e["type"] == "node_progress" and e["node_id"] == "loop":
            cancel_event.set()

    with pytest.raises(PipelineCancelledError):
        Pipeline(spec).run_with_progress(
            progress_callback=cb, cancel_event=cancel_event
        )

    # loop 노드는 started 후 cancelled (finished 아님)
    loop_types = [e["type"] for e in events if e.get("node_id") == "loop"]
    assert "started" in loop_types
    assert "cancelled" in loop_types
    assert "finished" not in loop_types
    # 루프가 1000회 다 돌기 전에 중단 — node_progress가 일부만
    np_done = [
        e["done"] for e in events
        if e["type"] == "node_progress" and e["node_id"] == "loop"
    ]
    assert np_done and max(np_done) < 1000


def test_run_with_progress_respects_cancel_event_between_nodes():
    """cancel_event가 set되면 다음 노드 실행 전 멈추고 PipelineCancelledError 발생."""
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    cancel_event = threading.Event()
    events: list[dict] = []

    def cb(e: dict) -> None:
        events.append(e)
        # n1 완료 직후 cancel
        if e["type"] == "finished" and e["node_id"] == "n1":
            cancel_event.set()

    with pytest.raises(PipelineCancelledError):
        Pipeline(spec).run_with_progress(
            progress_callback=cb, cancel_event=cancel_event
        )

    started_nodes = {e["node_id"] for e in events if e["type"] == "started"}
    assert "n1" in started_nodes
    # n2/n3는 시작 안 함
    assert "n2" not in started_nodes
    assert "n3" not in started_nodes
