"""TradeNode — Phase 2 3모드 메타노드 (ADR 0005/0006).

같은 매매 분석 파이프라인을 mode로 3가지 실행: 백테스트(과거 시뮬,
기존 Backtest 위임)·실테스트(KIS 모의계좌 전진 자동주문)·실운영
(실계좌, **Phase 2 코드경로 0 — 즉시 거부**, ADR 0006). 진입/청산
규칙 파라미터·엔진 공유(ADR 0005; 본격 공유 엔진 추출은 S2).
"""

from __future__ import annotations

from typing import Literal

import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, MetaNode, ParamsBase
from ..errors import NodeContractError

Mode = Literal["백테스트", "실테스트", "실운영"]


class TradeParams(ParamsBase):
    mode: Mode = Field(
        default="백테스트",
        description=(
            "실행 모드. 백테스트=과거 시뮬, 실테스트=KIS 모의계좌 전진 "
            "자동주문, 실운영=실계좌(Phase 2 범위 밖, 별도 go-live ADR "
            "전까지 차단)."
        ),
    )
    order_qty: int = Field(
        default=1,
        ge=1,
        description="실테스트 시 1종목 시장가 매수 수량(고정주). S1 tracer.",
    )
    sort_by_column: str | None = Field(
        default=None,
        description="실테스트 발굴 상위 1종목 선택 기준 컬럼(내림차순). 미지정=첫 행.",
    )


class TradeNode(MetaNode):
    type_name = "trade"
    display_name = "Trade"
    Params = TradeParams

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        params: TradeParams = self.params  # type: ignore[assignment]
        if params.mode == "실운영":
            # ADR 0006: 실운영(실계좌 자동주문)은 Phase 2 코드경로 0.
            # 발굴/주문 어떤 것도 수행하지 않고 즉시 거부.
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실운영(실계좌)은 Phase 2 범위 밖 — 별도 go-live ADR "
                    "전까지 차단됨 (ADR 0006). 모의 검증은 mode=실테스트."
                ),
            )
        if params.mode == "실테스트":
            return self._run_paper(sub_runner, context, params)
        # mode == "백테스트": S1 경계 — 기존 Backtest 노드 사용.
        # TradeNode로의 백테스트 흡수(공유 규칙 엔진 통합)는 S2 작업.
        raise NodeContractError(
            type_name=self.type_name,
            message=(
                "백테스트는 기존 Backtest 노드를 사용하세요. TradeNode "
                "백테스트 모드 통합(공유 규칙 엔진)은 Phase 2 S2 작업입니다."
            ),
        )

    _RESULT_COLS = [
        "ticker", "ordered_qty", "filled_qty",
        "avg_price", "order_no", "status",
    ]

    def _run_paper(
        self, sub_runner, context: ExecutionContext, params: TradeParams
    ) -> pd.DataFrame:
        tc = context.trade_client
        if tc is None:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "실테스트는 ExecutionContext.trade_client(모의 주문 "
                    "클라이언트)가 필요합니다 (ADR 0005/0006)."
                ),
            )
        result = sub_runner.run_at(context.now())
        rows = (
            result.node_results.get(result.terminal_node_ids[0], [])
            if result.terminal_node_ids
            else []
        )
        if not rows:
            return pd.DataFrame(columns=self._RESULT_COLS)

        df = pd.DataFrame(rows)
        if params.sort_by_column and params.sort_by_column in df.columns:
            df = df.sort_values(
                params.sort_by_column, ascending=False, kind="mergesort"
            )
        picked = df.iloc[0]
        ticker = str(picked["ticker"])

        od = tc.order_cash_buy(ticker, params.order_qty)
        order_no = str(od.get("output", {}).get("ODNO", ""))
        fill = tc.inquire_order_fill(order_no)
        return pd.DataFrame(
            [
                {
                    "ticker": ticker,
                    "ordered_qty": params.order_qty,
                    "filled_qty": fill["filled_qty"],
                    "avg_price": fill["avg_price"],
                    "order_no": fill["order_no"],
                    "status": fill["status"],
                }
            ]
        )
