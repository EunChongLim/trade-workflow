"""청산 신호 노드 — positions 주입 + 당일 OHLCV로 decide_exit 래핑 (ADR 0008 슬라이스 3).

노드가 청산 대상 + exit_reason + price_policy를 결정하고, 엔진이 price_policy를
체결가로 해석한다 (갭-체결 ADR 0001 보존; 결정=노드, 체결=엔진 경계).
"""

from __future__ import annotations

from datetime import timedelta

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
from .scores import _return_volatility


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
    ma_break_period: int | None = Field(
        default=None,
        ge=2,
        description=(
            "이동평균 기간(예 20). 종가 < 직전 N일 종가 평균이면 추세 이탈 청산 "
            "(종가 체결, ADR 0008 슬라이스 5)."
        ),
    )
    disaster_stop_pct: float | None = Field(
        default=None,
        gt=0,
        description=(
            "재앙 손절 비율(예 0.10=-10%). 갭 등 추세지표 전 큰 손실 방어 최후선 "
            "(갭-체결, ADR 0008 슬라이스 5)."
        ),
    )
    vol_short_period: int | None = Field(
        default=None,
        ge=2,
        description="단기(현재) 변동성 기간. vol_long_period·vol_exit_ratio와 함께 변동성 이탈 청산.",
    )
    vol_long_period: int | None = Field(
        default=None, ge=2, description="장기(평소) 변동성 기간."
    )
    vol_exit_ratio: float | None = Field(
        default=None,
        gt=0,
        description="변동성 이탈 임계. 단기/장기 변동성 비율 ≥ 이 값이면 청산(종가, 평소 N배 급변).",
    )

    @model_validator(mode="after")
    def _validate(self) -> "LiquidationParams":
        vol_on = self.vol_exit_ratio is not None
        if (
            self.stop_loss_pct is None
            and self.take_profit_pct is None
            and self.hold_days is None
            and self.ma_break_period is None
            and self.disaster_stop_pct is None
            and not vol_on
        ):
            raise ValueError(
                "LiquidationParams: 청산 규칙 최소 1개 "
                "(stop_loss_pct / take_profit_pct / hold_days / ma_break_period / "
                "disaster_stop_pct / vol_exit_ratio)"
            )
        if vol_on and (
            self.vol_short_period is None or self.vol_long_period is None
        ):
            raise ValueError(
                "vol_exit_ratio는 vol_short_period·vol_long_period가 필요합니다"
            )
        if (
            self.vol_short_period is not None
            and self.vol_long_period is not None
            and self.vol_short_period >= self.vol_long_period
        ):
            raise ValueError("vol_short_period must be < vol_long_period")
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
        ma_period = self.params.ma_break_period
        vol_long = self.params.vol_long_period
        # 추세 트리거(20MA·변동성)는 과거 종가가 필요 — 없으면 당일 1봉만(후방호환).
        hist = max(ma_period or 0, vol_long or 0)
        start = today - timedelta(days=hist * 2 + 14) if hist else today
        out_rows: list[dict] = []
        for _, row in df.iterrows():
            ohlcv = ds.get_ohlcv([row["ticker"]], start, today)
            if len(ohlcv) == 0:
                continue  # 당일 데이터 없음(정지 등) — 다음 시점 재시도
            ohlcv = ohlcv.sort_values("date")
            r = ohlcv.iloc[-1]  # 당일 = 최신 바
            bar = Bar(
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
            )
            ma_break_price = None
            if ma_period is not None and len(ohlcv) >= ma_period:
                ma_break_price = float(ohlcv["close"].iloc[-ma_period:].mean())
            vol_ratio = None
            if self.params.vol_exit_ratio is not None:
                short_vol = _return_volatility(ohlcv, self.params.vol_short_period)
                long_vol = _return_volatility(ohlcv, vol_long)
                if short_vol is not None and long_vol is not None and long_vol > 0:
                    vol_ratio = short_vol / long_vol
            intent = decide_exit(
                entry_price=float(row["avg_price"]),
                bar=bar,
                days_held=int(row.get("days_held", 0) or 0),
                stop_loss_pct=self.params.stop_loss_pct,
                take_profit_pct=self.params.take_profit_pct,
                hold_days=self.params.hold_days,
                ma_break_price=ma_break_price,
                vol_ratio=vol_ratio,
                vol_exit_ratio=self.params.vol_exit_ratio,
                disaster_stop_pct=self.params.disaster_stop_pct,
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
        if policy == "disaster_stop":
            return entry_price * (1.0 - self.params.disaster_stop_pct)
        return entry_price * (1.0 + self.params.take_profit_pct)  # take
