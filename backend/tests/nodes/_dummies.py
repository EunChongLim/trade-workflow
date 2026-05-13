"""테스트 전용 더미 노드 모음. 실제 노드 구현체는 작업 단위 4에서 추가."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase


class DummySource(Node):
    type_name = "dummy_source"
    category = NodeCategory.SOURCE
    display_name = "Dummy Source"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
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


class DummyAddColumn(Node):
    type_name = "dummy_add_column"
    category = NodeCategory.SCORE
    display_name = "Dummy Add Column"
    Params = DummyAddColumnParams

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        out = df.copy()
        out[self.params.column] = self.params.value
        return out


class DummyDropRowsParams(ParamsBase):
    keep_top_n: int = Field(default=2, ge=0)


class DummyDropRows(Node):
    type_name = "dummy_drop_rows"
    category = NodeCategory.FILTER
    display_name = "Dummy Drop Rows"
    Params = DummyDropRowsParams

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        return df.head(self.params.keep_top_n).copy()


class DummyOutput(Node):
    type_name = "dummy_output"
    category = NodeCategory.OUTPUT
    display_name = "Dummy Output"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        return df.copy()


class DummyFailing(Node):
    type_name = "dummy_failing"
    category = NodeCategory.FILTER
    display_name = "Dummy Failing"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        raise RuntimeError("boom")


ALL_DUMMIES: list[type[Node]] = [
    DummySource,
    DummyAddColumn,
    DummyDropRows,
    DummyOutput,
    DummyFailing,
]
