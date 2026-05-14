"""Output 카테고리 노드 구현체."""

from __future__ import annotations

import pandas as pd

from ..base import ExecutionContext, OutputNode, ParamsBase


class ResultListOutputNode(OutputNode):
    """파이프라인 결과를 그대로 노출 — 대시보드 표시는 프론트엔드 영역.

    Output 노드는 passthrough라 sort/limit 같은 변형은 하지 않는다. 정렬·상위 N
    추출이 필요하면 Score + Filter 조합으로 표현한다. (node-catalog의
    sort_by/top_n 파라미터는 MVP 1 이후 검토 항목.)
    """

    type_name = "result_list"
    display_name = "결과 리스트"
    Params = ParamsBase

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # Pipeline.node_results에 자동 포함되므로 외부 효과 없음
        pass
