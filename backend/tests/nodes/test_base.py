import pandas as pd
import pytest
from pydantic import ValidationError

from swing_trader.nodes.base import (
    CombineNode,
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


def test_regular_node_requires_run_implementation():
    # RegularNode를 상속만 하고 run을 구현하지 않으면 인스턴스화 불가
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

        def run(self, inputs: list[pd.DataFrame]) -> pd.DataFrame:
            return inputs[0] if inputs else pd.DataFrame()

    node = TrivialRegular(ParamsBase())
    out = node.run([pd.DataFrame({"ticker": ["005930"]})])
    assert list(out["ticker"]) == ["005930"]


def test_meta_node_is_abstract_marker_under_node():
    # MetaNode는 현 시점에서 marker class (Phase 2 구체화 예정).
    # Node의 자식이며 RegularNode와 형제이다.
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

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    out = MySource(ParamsBase()).run([])
    assert list(out["ticker"]) == ["005930"]
    assert list(out["name"]) == ["삼성전자"]


def test_source_node_rejects_non_empty_inputs():
    class MySource(SourceNode):
        type_name = "my_source"
        display_name = "My Source"

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"ticker": "005930"}])

    node = MySource(ParamsBase())
    with pytest.raises(NodeContractError) as exc_info:
        node.run([pd.DataFrame()])
    assert exc_info.value.type_name == "my_source"
    assert "0 inputs" in exc_info.value.message


def test_source_node_output_must_have_ticker_column():
    class BadSource(SourceNode):
        type_name = "bad_source"
        display_name = "Bad Source"

        def _produce(self) -> pd.DataFrame:
            return pd.DataFrame([{"name": "삼성전자"}])

    with pytest.raises(NodeContractError) as exc_info:
        BadSource(ParamsBase()).run([])
    assert "ticker" in exc_info.value.message


# ─────────────────────────────────────────────────────────────────────
# FilterNode
# ─────────────────────────────────────────────────────────────────────


def _make_filter_node(filter_impl):
    class MyFilter(FilterNode):
        type_name = "my_filter"
        display_name = "My Filter"

        def _filter(self, df: pd.DataFrame) -> pd.DataFrame:
            return filter_impl(df)

    return MyFilter(ParamsBase())


def test_filter_node_fixes_category_and_arity():
    assert FilterNode.category == NodeCategory.FILTER
    assert FilterNode.min_inputs == 1
    assert FilterNode.max_inputs == 1


def test_filter_node_run_invokes_filter_hook():
    node = _make_filter_node(lambda df: df.head(1))
    out = node.run([pd.DataFrame([{"ticker": "005930"}, {"ticker": "000660"}])])
    assert list(out["ticker"]) == ["005930"]


def test_filter_node_rejects_wrong_arity():
    node = _make_filter_node(lambda df: df)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([])
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([pd.DataFrame([{"ticker": "005930"}]), pd.DataFrame()])


def test_filter_node_rejects_missing_ticker_in_input():
    node = _make_filter_node(lambda df: df)
    with pytest.raises(NodeContractError, match="ticker"):
        node.run([pd.DataFrame([{"name": "삼성전자"}])])


def test_filter_node_rejects_increased_row_count():
    # Filter는 행을 늘릴 수 없음
    node = _make_filter_node(
        lambda df: pd.concat([df, df], ignore_index=True)  # 행 늘림
    )
    with pytest.raises(NodeContractError, match="row count"):
        node.run([pd.DataFrame([{"ticker": "005930"}])])


def test_filter_node_rejects_column_set_change():
    # Filter는 컬럼을 추가/삭제할 수 없음
    node_add = _make_filter_node(lambda df: df.assign(score=1.0))
    with pytest.raises(NodeContractError, match="columns"):
        node_add.run([pd.DataFrame([{"ticker": "005930"}])])

    node_drop = _make_filter_node(lambda df: df.drop(columns=["name"]))
    with pytest.raises(NodeContractError, match="columns"):
        node_drop.run([pd.DataFrame([{"ticker": "005930", "name": "삼성"}])])


# ─────────────────────────────────────────────────────────────────────
# ScoreNode
# ─────────────────────────────────────────────────────────────────────


def _make_score_node(score_impl):
    class MyScore(ScoreNode):
        type_name = "my_score"
        display_name = "My Score"

        def _score(self, df: pd.DataFrame) -> pd.DataFrame:
            return score_impl(df)

    return MyScore(ParamsBase())


def test_score_node_fixes_category_and_arity():
    assert ScoreNode.category == NodeCategory.SCORE
    assert ScoreNode.min_inputs == 1
    assert ScoreNode.max_inputs == 1


def test_score_node_run_invokes_score_hook_and_keeps_row_count():
    node = _make_score_node(lambda df: df.assign(score_volume=87.5))
    out = node.run([pd.DataFrame([{"ticker": "005930"}, {"ticker": "000660"}])])
    assert list(out["ticker"]) == ["005930", "000660"]
    assert list(out["score_volume"]) == [87.5, 87.5]


def test_score_node_rejects_wrong_arity():
    node = _make_score_node(lambda df: df)
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([])


def test_score_node_rejects_row_count_change():
    node = _make_score_node(lambda df: df.head(0))  # 행 줄임
    with pytest.raises(NodeContractError, match="row count"):
        node.run([pd.DataFrame([{"ticker": "005930"}])])


def test_score_node_rejects_dropping_input_columns():
    # Score는 입력 컬럼을 잃을 수 없음
    node = _make_score_node(
        lambda df: df[["ticker"]].assign(score_x=1.0)  # name 컬럼 누락
    )
    with pytest.raises(NodeContractError, match="columns"):
        node.run([pd.DataFrame([{"ticker": "005930", "name": "삼성"}])])


# ─────────────────────────────────────────────────────────────────────
# CombineNode
# ─────────────────────────────────────────────────────────────────────


def _make_combine_node(combine_impl):
    class MyCombine(CombineNode):
        type_name = "my_combine"
        display_name = "My Combine"

        def _combine(self, inputs: list[pd.DataFrame]) -> pd.DataFrame:
            return combine_impl(inputs)

    return MyCombine(ParamsBase())


def test_combine_node_fixes_category_and_arity():
    assert CombineNode.category == NodeCategory.COMBINE
    assert CombineNode.min_inputs == 2
    assert CombineNode.max_inputs is None  # 무제한


def test_combine_node_run_invokes_combine_hook():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    out = node.run(
        [
            pd.DataFrame([{"ticker": "005930"}]),
            pd.DataFrame([{"ticker": "000660"}]),
        ]
    )
    assert set(out["ticker"]) == {"005930", "000660"}


def test_combine_node_accepts_more_than_two_inputs():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    out = node.run(
        [
            pd.DataFrame([{"ticker": "005930"}]),
            pd.DataFrame([{"ticker": "000660"}]),
            pd.DataFrame([{"ticker": "035420"}]),
        ]
    )
    assert len(out) == 3


def test_combine_node_rejects_fewer_than_two_inputs():
    node = _make_combine_node(lambda dfs: dfs[0])
    with pytest.raises(NodeContractError, match="2"):
        node.run([pd.DataFrame([{"ticker": "005930"}])])


def test_combine_node_rejects_missing_ticker_in_any_input():
    node = _make_combine_node(lambda dfs: pd.concat(dfs, ignore_index=True))
    with pytest.raises(NodeContractError, match="ticker"):
        node.run(
            [
                pd.DataFrame([{"ticker": "005930"}]),
                pd.DataFrame([{"name": "삼성"}]),  # ticker 없음
            ]
        )


def test_combine_node_output_must_have_ticker():
    node = _make_combine_node(lambda dfs: dfs[0].drop(columns=["ticker"]))
    with pytest.raises(NodeContractError, match="ticker"):
        node.run(
            [
                pd.DataFrame([{"ticker": "005930"}]),
                pd.DataFrame([{"ticker": "000660"}]),
            ]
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

        def _emit(self, df: pd.DataFrame) -> None:
            emitted.append(df)

    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])
    out = MyOutput(ParamsBase()).run([df_in])
    assert out is df_in  # passthrough — 새 객체 아닌 동일 객체
    assert len(emitted) == 1
    assert emitted[0] is df_in


def test_output_node_rejects_wrong_arity():
    class MyOutput(OutputNode):
        type_name = "my_output"
        display_name = "My Output"

        def _emit(self, df: pd.DataFrame) -> None:  # pragma: no cover
            pass

    node = MyOutput(ParamsBase())
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([])
    with pytest.raises(NodeContractError, match="1 input"):
        node.run([pd.DataFrame([{"ticker": "x"}]), pd.DataFrame([{"ticker": "y"}])])


def test_output_node_rejects_missing_ticker():
    class MyOutput(OutputNode):
        type_name = "my_output"
        display_name = "My Output"

        def _emit(self, df: pd.DataFrame) -> None:  # pragma: no cover
            pass

    with pytest.raises(NodeContractError, match="ticker"):
        MyOutput(ParamsBase()).run([pd.DataFrame([{"name": "삼성"}])])
