"""Backtest 메타 노드 — 시점 재실행 기반 매매 시뮬레이션.

ADR 0001(메타 노드) + ADR 0003(매매 규칙=파라미터) + ADR 0005(공유
규칙 엔진·실행 어댑터). 결정·시뮬 오케스트레이션은 ``..sim_adapter``로
추출됨 — 본 노드는 ``data_source`` 보장 후 위임하는 얇은 어댑터 노드.
(BacktestNode→Trade(mode=백테스트) 일원화는 S2 후속.)
"""

from __future__ import annotations

import pandas as pd

from ..base import ExecutionContext, MetaNode
from ..errors import NodeContractError
from ..sim_adapter import BacktestParams, run_backtest

__all__ = ["BacktestNode", "BacktestParams"]


class BacktestNode(MetaNode):
    """입력 파이프라인을 과거 기간에 반복 실행해 매매를 시뮬레이션하는 메타 노드.

    ``start_date``~``end_date`` 영업일을 순회하며 각 시점의 발굴 결과를 진입 규칙
    (``entry_rule``)대로 매수하고 청산 규칙(손절/익절/보유일)대로 매도한다.
    동시 보유는 ``max_positions``로 제한. 출력은 거래내역 DataFrame + 누적 수익률/
    MDD/승률 등 ``metrics``·``equity_curve`` (다른 Output 노드로 연결 가능).
    """

    type_name = "backtest"
    display_name = "백테스트"
    Params = BacktestParams

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        params: BacktestParams = self.params  # type: ignore[assignment]
        if context.data_source is None:
            raise NodeContractError(
                type_name=self.type_name,
                message="Backtest requires ExecutionContext.data_source",
            )
        return run_backtest(params, sub_runner, context)
