"""Output 카테고리 노드 구현체."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError
from ..sandbox import UnsafeOutputPathError, outputs_root, safe_output_path


class ResultListOutputNode(OutputNode):
    """파이프라인 결과를 그대로 노출 — 대시보드 표시는 프론트엔드 영역.

    Output 노드는 passthrough라 sort/limit 같은 변형은 하지 않는다. 정렬·상위 N
    추출이 필요하면 Score + Filter 조합으로 표현한다. (node-catalog의
    sort_by/top_n 파라미터는 MVP 1 이후 검토 항목.)
    """

    type_name = "result_list"
    display_name = "결과 리스트"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ParamsBase

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # Pipeline.node_results에 자동 포함되므로 외부 효과 없음
        pass


class ExcelDownloadOutputParams(ParamsBase):
    filename: str = Field(
        min_length=1,
        description=(
            "저장할 xlsx 파일 이름 — 내 출력 폴더(.cache/users/<나>/outputs) "
            "기준 상대 경로. 절대경로·드라이브·상위 폴더(..)는 거부된다."
        ),
    )
    include_columns: list[str] | None = Field(
        default=None,
        description="저장할 컬럼 리스트. None이면 전체 컬럼.",
    )


class ExcelDownloadOutputNode(OutputNode):
    """입력 DataFrame을 xlsx 파일로 저장한다.

    ``include_columns`` 지정 시 해당 컬럼만 (입력 컬럼에 없으면 에러). 입력 DataFrame은
    그대로 passthrough — 후속 노드 (예: 텔레그램 알림)로 연결 가능.
    """

    type_name = "excel_download"
    display_name = "엑셀 다운로드"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ExcelDownloadOutputParams

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        to_save = df
        if self.params.include_columns is not None:
            missing = [c for c in self.params.include_columns if c not in df.columns]
            if missing:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=f"include_columns missing from input: {missing}",
                )
            to_save = df[self.params.include_columns]
        to_save.to_excel(self._resolve_target(context), index=False)

    def _resolve_target(self, context: ExecutionContext):
        """쓸 경로 — 사용자 컨텍스트가 있으면 그 출력 폴더 안으로 **강제**한다.

        경로 이탈은 조용히 정규화하지 않고 `NodeContractError`로 알린다
        (이슈 14 D항 — "사용자가 파일이 어디 갔는지 헤매지 않게").
        """
        if context.user_data_root is None:
            return self.params.filename
        root = outputs_root(context.user_data_root)
        try:
            target = safe_output_path(root, self.params.filename, what="엑셀 저장")
        except UnsafeOutputPathError as e:
            raise NodeContractError(type_name=self.type_name, message=str(e)) from e
        target.parent.mkdir(parents=True, exist_ok=True)
        return target
