import pandas as pd
import pytest
from pydantic import ValidationError

from swing_trader.nodes.base import (
    CombineNode,
    ExecutionContext,
    FilterNode,
    MetaNode,
    Node,
    NodeCategory,
    OutputNode,
    ParamsBase,
    RegularNode,
    ScoreNode,
    SourceNode,
)
from swing_trader.nodes.errors import NodeContractError

CTX = ExecutionContext()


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


def test_execution_context_default_is_empty():
    ctx = ExecutionContext()
    assert ctx.data_source is None
    assert ctx.reference_time is None


def test_execution_context_now_returns_today_when_reference_time_unset():
    from datetime import date

    ctx = ExecutionContext()
    assert ctx.now() == date.today()


def test_execution_context_now_returns_reference_time_when_set():
    from datetime import date

    ctx = ExecutionContext(reference_time=date(2025, 1, 15))
    assert ctx.now() == date(2025, 1, 15)


def test_regular_node_requires_run_implementation():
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

        def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
            return inputs[0] if inputs else pd.DataFrame()

    node = TrivialRegular(ParamsBase())
    out = node.run([pd.DataFrame({"ticker": ["005930"]})], CTX)
    assert list(out["ticker"]) == ["005930"]


def test_meta_node_is_abstract_marker_under_node():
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

        def _produce(self, context: ExecutionContext) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    out = MySource(ParamsBase()).run([], CTX)
    assert list(out["ticker"]) == ["005930"]
    assert list(out["name"]) == ["삼성전자"]


def test_source_node_receives_context_in_produce():
    captured: list[ExecutionContext] = []

    class MySource(SourceNode):
        type_name = "my_source"
        display_name = "My Source"

        def _produce(self, context: ExecutionContext) -> pd.DataFrame:
            captured.append(context)
            return pd.DataFrame([{"ticker": "005930"}])

    ctx = ExecutionContext()
    MySource(ParamsBase()).run([], ctx)
    assert captured[0] is ctx


def test_source_node_rejects_non_empty_inputs():
    class MySource(SourceNode):
        type_name = "my_source"
        display_name = "My Source"

        def _produce(self, context: ExecutionContext) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930"}])

    node = MySource(ParamsBase())
    with pytest.raises(NodeContractError) as exc_info:
        node.run([pd.DataFrame()], CTX)
    assert exc_info.value.type_name == "my_source"
    assert "0 inputs" in exc_info.value.message


def test_source_node_output_must_have_ticker_column():
    class BadSource(SourceNode):
        type_name = "bad_source"
        display_name = "Bad Source"

        def _produce(self, context: ExecutionContext) -> pd.DataFrame:
            return pd.DataFrame([{"name": "삼성전자"}])

    with pytest.raises(NodeContractError) as exc_info:
        BadSource(ParamsBase()).run([], CTX)
    assert "ticker" in exc_info.value.message


# ─────────────────────────────────────────────────────────────────────
# FilterNode
# ─────────────────────────────────────────────────────────────────────


def _make_filter_node(filter_impl):
    class MyFilter(FilterNode):
        type_name = "my_filter"
        display_name = "My Filter"

        def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
            return filter_impl(df)

    return MyFilter(ParamsBase())


def test_filter_node_fixes_category_and_arity():
    assert FilterNode.category == NodeCategory.FILTER
    assert FilterNode.min_inputs == 1
    assert FilterNode.max_inputs == 1


def test_filter_node_run_invokes_filter_hook():
    node = _make_filter_node(lambda df: df.head(1))
    out = node.run([pd.DataFrame([{"ticker": "005930"}, {"ticker": "000660"}])], CTX)
    assert list(out["ticker"]) == ["005930"]


def test_filter_node_rejects_wrong_arity():
    node = _make_filter_node(lambda df: df)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([], CTX)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([pd.DataFrame([{"ticker": "005930"}]), pd.DataFrame()], CTX)


def test_filter_node_rejects_missing_ticker_in_input():
    node = _make_filter_node(lambda df: df)
    with pytest.raises(NodeContractError, match="ticker"):
        node.run([pd.DataFrame([{"name": "삼성전자"}])], CTX)


def test_filter_node_rejects_increased_row_count():
    node = _make_filter_node(lambda df: pd.concat([df, df], ignore_index=True))
    with pytest.raises(NodeContractError, match="row count"):
        node.run([pd.DataFrame([{"ticker": "005930"}])], CTX)


def test_filter_node_rejects_column_set_change():
    node_add = _make_filter_node(lambda df: df.assign(score=1.0))
    with pytest.raises(NodeContractError, match="columns"):
        node_add.run([pd.DataFrame([{"ticker": "005930"}])], CTX)

    node_drop = _make_filter_node(lambda df: df.drop(columns=["name"]))
    with pytest.raises(NodeContractError, match="columns"):
        node_drop.run([pd.DataFrame([{"ticker": "005930", "name": "삼성"}])], CTX)


# ─────────────────────────────────────────────────────────────────────
# ScoreNode
# ─────────────────────────────────────────────────────────────────────


def _make_score_node(score_impl):
    class MyScore(ScoreNode):
        type_name = "my_score"
        display_name = "My Score"

        def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
            return score_impl(df)

    return MyScore(ParamsBase())


def test_score_node_fixes_category_and_arity():
    assert ScoreNode.category == NodeCategory.SCORE
    assert ScoreNode.min_inputs == 1
    assert ScoreNode.max_inputs == 1


def test_score_node_run_invokes_score_hook_and_keeps_row_count():
    node = _make_score_node(lambda df: df.assign(score_volume=87.5))
    out = node.run([pd.DataFrame([{"ticker": "005930"}, {"ticker": "000660"}])], CTX)
    assert list(out["ticker"]) == ["005930", "000660"]
    assert list(out["score_volume"]) == [87.5, 87.5]


def test_score_node_rejects_wrong_arity():
    node = _make_score_node(lambda df: df)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([], CTX)


def test_score_node_rejects_row_count_change():
    node = _make_score_node(lambda df: df.head(0))
    with pytest.raises(NodeContractError, match="row count"):
        node.run([pd.DataFrame([{"ticker": "005930"}])], CTX)


def test_score_node_rejects_dropping_input_columns():
    node = _make_score_node(lambda df: df[["ticker"]].assign(score_x=1.0))
    with pytest.raises(NodeContractError, match="columns"):
        node.run([pd.DataFrame([{"ticker": "005930", "name": "삼성"}])], CTX)


# ─────────────────────────────────────────────────────────────────────
# CombineNode
# ─────────────────────────────────────────────────────────────────────


def _make_combine_node(combine_impl):
    class MyCombine(CombineNode):
        type_name = "my_combine"
        display_name = "My Combine"

        def _combine(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
            return combine_impl(inputs)

    return MyCombine(ParamsBase())


def test_combine_node_fixes_category_and_arity():
    assert CombineNode.category == NodeCategory.COMBINE
    assert CombineNode.min_inputs == 2
    assert CombineNode.max_inputs is None


def test_combine_node_run_invokes_combine_hook():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    out = node.run(
        [
            pd.DataFrame([{"ticker": "005930"}]),
            pd.DataFrame([{"ticker": "000660"}]),
        ],
        CTX,
    )
    assert set(out["ticker"]) == {"005930", "000660"}


def test_combine_node_accepts_more_than_two_inputs():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    out = node.run(
        [
            pd.DataFrame([{"ticker": "005930"}]),
            pd.DataFrame([{"ticker": "000660"}]),
            pd.DataFrame([{"ticker": "035420"}]),
        ],
        CTX,
    )
    assert len(out) == 3


def test_combine_node_rejects_fewer_than_two_inputs():
    node = _make_combine_node(lambda dfs: dfs[0])
    with pytest.raises(NodeContractError, match="2"):
        node.run([pd.DataFrame([{"ticker": "005930"}])], CTX)


def test_combine_node_rejects_missing_ticker_in_any_input():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    with pytest.raises(NodeContractError, match="ticker"):
        node.run(
            [
                pd.DataFrame([{"ticker": "005930"}]),
                pd.DataFrame([{"name": "삼성"}]),
            ],
            CTX,
        )


def test_combine_node_output_must_have_ticker():
    node = _make_combine_node(lambda dfs: dfs[0].drop(columns=["ticker"]))
    with pytest.raises(NodeContractError, match="ticker"):
        node.run(
            [
                pd.DataFrame([{"ticker": "005930"}]),
                pd.DataFrame([{"ticker": "000660"}]),
            ],
            CTX,
        )


# ─────────────────────────────────────────────────────────────────────
# OutputNode
# ─────────────────────────────────────────────────────────────────────


def test_output_node_fixes_category_and_arity():
    assert OutputNode.category == NodeCategory.OUTPUT
    assert OutputNode.min_inputs == 1
    assert OutputNode.max_inputs == 1


def test_output_node_returns_input_passthrough_and_calls_emit():
    emitted: list[pd.DataFrame] = []

    class MyOutput(OutputNode):
        type_name = "my_output"
        display_name = "My Output"

        def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
            emitted.append(df)

    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])
    out = MyOutput(ParamsBase()).run([df_in], CTX)
    assert out is df_in
    assert len(emitted) == 1
    assert emitted[0] is df_in


def test_output_node_rejects_wrong_arity():
    class MyOutput(OutputNode):
        type_name = "my_output"
        display_name = "My Output"

        def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:  # pragma: no cover
            pass

    node = MyOutput(ParamsBase())
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([], CTX)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([pd.DataFrame([{"ticker": "x"}]), pd.DataFrame([{"ticker": "y"}])], CTX)


def test_output_node_rejects_missing_ticker():
    class MyOutput(OutputNode):
        type_name = "my_output"
        display_name = "My Output"

        def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:  # pragma: no cover
            pass

    with pytest.raises(NodeContractError, match="ticker"):
        MyOutput(ParamsBase()).run([pd.DataFrame([{"name": "삼성"}])], CTX)
