"""청산 신호 노드 — positions 주입 + 당일 OHLCV로 decide_exit 래핑 (ADR 0008 슬라이스 3).

노드가 청산 대상 + exit_reason + price_policy를 결정하고, 엔진이 price_policy를
체결가로 해석한다 (갭-체결 ADR 0001 보존; 결정=노드, 체결=엔진 경계).
"""

from __future__ import annotations

import pandas as pd
from pydantic import Field, model_validator

from ..base import (
    ExecutionContext,
    NodeCategory,
    ParamsBase,
    RegularNode,
    _require_ticker_column,
)
from ..errors import NodeContractError
from ..rule_engine import Bar, decide_exit


class LiquidationParams(ParamsBase):
    stop_loss_pct: float | None = Field(
        default=None, gt=0, description="손절 비율. 진입가(평균단가) 대비 하락 (예: 0.05=-5%)."
    )
    take_profit_pct: float | None = Field(
        default=None, gt=0, description="익절 비율. 진입가 대비 상승 (예: 0.1=+10%)."
    )
    hold_days: int | None = Field(
        default=None, ge=1, description="보유 영업일 경과 시 시간 청산 (positions의 days_held 기준)."
    )

    @model_validator(mode="after")
    def _validate(self) -> "LiquidationParams":
        if (
            self.stop_loss_pct is None
            and self.take_profit_pct is None
            and self.hold_days is None
        ):
            raise ValueError(
                "LiquidationParams: 청산 규칙 최소 1개 "
                "(stop_loss_pct / take_profit_pct / hold_days)"
            )
        return self


class LiquidationSignalNode(RegularNode):
    """보유 positions 중 청산 대상을 손절/익절/시간 규칙으로 거른다 (ADR 0008 슬라이스 3).

    엔진이 주입한 positions(ticker/avg_price/days_held)를 받아 당일 OHLCV로
    ``decide_exit``(first-trigger 우선순위 + 갭-체결 ADR 0001)를 적용한다. 청산
    대상에 ``exit_reason``·``price_policy`` 컬럼을 붙여 반환하고, 엔진이 price_policy를
    체결가로 해석한다. 미터치 종목은 행에서 제거. 실거래 positions는 days_held가
    없으면 0으로 보아 시간 청산 자동 skip.
    """

    category = NodeCategory.LIQUIDATION
    min_inputs = 1
    max_inputs = 1
    type_name = "liquidation_signal"
    display_name = "청산 신호"
    Params = LiquidationParams

    def run(
        self, inputs: list[pd.DataFrame], context: ExecutionContext
    ) -> pd.DataFrame:
        if len(inputs) != 1:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Liquidation node expects 1 input, got {len(inputs)}",
            )
        df = inputs[0]
        _require_ticker_column(df, type_name=self.type_name, role="input")
        ds = context.data_source
        if ds is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out_cols = list(df.columns) + ["exit_reason", "price_policy", "exit_price"]
        if len(df) == 0:
            return pd.DataFrame(columns=out_cols)

        today = context.now()
        out_rows: list[dict] = []
        for _, row in df.iterrows():
            ohlcv = ds.get_ohlcv([row["ticker"]], today, today)
            if len(ohlcv) == 0:
                continue  # 당일 데이터 없음(정지 등) — 다음 시점 재시도
            r = ohlcv.iloc[0]
            bar = Bar(
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
            )
            intent = decide_exit(
                entry_price=float(row["avg_price"]),
                bar=bar,
                days_held=int(row.get("days_held", 0) or 0),
                stop_loss_pct=self.params.stop_loss_pct,
                take_profit_pct=self.params.take_profit_pct,
                hold_days=self.params.hold_days,
            )
            if intent is None:
                continue
            exit_price = self._exit_price(
                intent.price_policy, bar, float(row["avg_price"])
            )
            out_rows.append(
                {
                    **row.to_dict(),
                    "exit_reason": intent.reason,
                    "price_policy": intent.price_policy,
                    "exit_price": exit_price,
                }
            )
        return pd.DataFrame(out_rows, columns=out_cols)

    def _exit_price(self, policy: str, bar: Bar, entry_price: float) -> float:
        """price_policy를 그 바에 해석한 체결가 (sim_adapter ``_resolve_sim_exit_price``
        와 동형). stop/take는 진입가 대비 노드 파라미터로, open/close는 바로 — 갭-체결
        의미론(ADR 0001)을 노드가 보존한다."""
        if policy == "open":
            return bar.open
        if policy == "close":
            return bar.close
        if policy == "stop":
            return entry_price * (1.0 - self.params.stop_loss_pct)
        return entry_price * (1.0 + self.params.take_profit_pct)  # take
