"""Source 카테고리 노드 구현체."""

from __future__ import annotations

import pandas as pd

from ..base import ExecutionContext, ParamsBase, SourceNode


class KOSPI200SourceNode(SourceNode):
    """코스피200 구성 종목 전체를 노드 데이터 모델로 출력한다."""

    type_name = "kospi200_source"
    display_name = "코스피200"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        return context.data_source.get_kospi200()
