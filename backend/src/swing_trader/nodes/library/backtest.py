"""Backtest 메타 노드 — 시점 재실행 기반 매매 시뮬레이션.

작업 단위 3a (현재): 단일 시점에서 sub-pipeline 1회 실행, terminal 결과 반환.
작업 단위 3b: 시점 N개 순회 + 진입/청산 규칙 + 거래내역 DataFrame 반환.
"""

from __future__ import annotations

import pandas as pd

from ..base import ExecutionContext, MetaNode, ParamsBase
from ..errors import NodeContractError


class BacktestParams(ParamsBase):
    """3a는 파라미터 없음. 3b에서 start_date/end_date/interval/entry_rule/exit_rule/max_positions 추가."""


class BacktestNode(MetaNode):
    type_name = "backtest"
    display_name = "백테스트"
    Params = BacktestParams

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        ref = context.now()
        result = sub_runner.run_at(ref)
        if len(result.terminal_node_ids) != 1:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    f"Backtest sub-pipeline must have exactly 1 terminal node, "
                    f"got {len(result.terminal_node_ids)}"
                ),
            )
        terminal_id = result.terminal_node_ids[0]
        rows = result.node_results[terminal_id]
        return pd.DataFrame(rows)
