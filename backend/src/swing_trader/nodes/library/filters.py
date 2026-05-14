"""Filter 카테고리 노드 구현체."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, FilterNode, ParamsBase


def _today() -> date:
    """``date.today``를 모듈 경계로 노출 — 테스트에서 monkeypatch."""
    return date.today()


class BoxBreakoutFilterParams(ParamsBase):
    box_period: int = Field(default=60, ge=2, description="직전 N일 박스권 길이")
    breakout_pct: float = Field(
        default=5.0, ge=0, description="박스권 상단 대비 돌파 임계 (%)"
    )


class BoxBreakoutFilterNode(FilterNode):
    """직전 N일 박스권을 X% 이상 돌파한 종목만 통과시킨다.

    박스권 = (직전 N일 high.max, 직전 N일 low.min). 기준일 close가
    box.high * (1 + breakout_pct/100) 초과면 통과. 기준일은 MVP 0에서
    ``date.today()``; Phase 2에서 ExecutionContext.reference_time으로 교체.
    """

    type_name = "box_breakout_filter"
    display_name = "박스권 돌파"
    Params = BoxBreakoutFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = _today()
        # box_period 영업일을 보장하기 위해 calendar 기준 2배 + buffer
        lookback_days = self.params.box_period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.box_period + 1:
                continue
            last_row = group.iloc[-1]
            prior = group.iloc[-(self.params.box_period + 1) : -1]
            box_high = prior["high"].max()
            threshold = box_high * (1 + self.params.breakout_pct / 100)
            if last_row["close"] > threshold:
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()
