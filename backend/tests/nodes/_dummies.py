"""테스트 전용 더미 노드 모음. 실제 노드 구현체는 작업 단위 4에서 추가."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from swing_trader.nodes.base import (
    CombineNode,
    ExecutionContext,
    FilterNode,
    Node,
    OutputNode,
    ParamsBase,
    ScoreNode,
    SourceNode,
)


class DummySource(SourceNode):
    type_name = "dummy_source"
    display_name = "Dummy Source"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
                {"ticker": "035420", "name": "NAVER"},
            ]
        )


class DummyAddColumnParams(ParamsBase):
    column: str = "score_dummy"
    value: float = 1.0


class DummyAddColumn(ScoreNode):
    type_name = "dummy_add_column"
    display_name = "Dummy Add Column"
    Params = DummyAddColumnParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        out = df.copy()
        out[self.params.column] = self.params.value
        return out


class DummyDropRowsParams(ParamsBase):
    keep_top_n: int = Field(default=2, ge=0)


class DummyDropRows(FilterNode):
    type_name = "dummy_drop_rows"
    display_name = "Dummy Drop Rows"
    Params = DummyDropRowsParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        return df.head(self.params.keep_top_n).copy()


class DummyOutput(OutputNode):
    type_name = "dummy_output"
    display_name = "Dummy Output"
    Params = ParamsBase

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # no-op; 베이스가 passthrough 처리
        pass


class DummyCombine(CombineNode):
    type_name = "dummy_combine"
    display_name = "Dummy Combine"
    Params = ParamsBase

    def _combine(
        self, inputs: list[pd.DataFrame], context: ExecutionContext
    ) -> pd.DataFrame:
        return pd.concat(inputs, ignore_index=True)


class DummyFailing(FilterNode):
    type_name = "dummy_failing"
    display_name = "Dummy Failing"
    Params = ParamsBase

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        raise RuntimeError("boom")


ALL_DUMMIES: list[type[Node]] = [
    DummySource,
    DummyAddColumn,
    DummyDropRows,
    DummyOutput,
    DummyCombine,
    DummyFailing,
]
