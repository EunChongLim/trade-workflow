"""Filter 카테고리 노드 구현체."""

from __future__ import annotations

from datetime import timedelta
from typing import ClassVar

import pandas as pd
from pydantic import Field, model_validator

from ..base import ExecutionContext, FilterNode, ParamsBase
from ..errors import NodeContractError


class BoxBreakoutFilterParams(ParamsBase):
    box_period: int = Field(default=60, ge=2, description="직전 N일 박스권 길이")
    breakout_pct: float = Field(default=5.0, ge=0, description="박스권 상단 대비 돌파 임계 (%)")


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

        today = context.now()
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


class VolumeSurgeFilterParams(ParamsBase):
    avg_period: int = Field(default=20, ge=2, description="직전 N일 평균 거래량 산출 기간")
    multiplier: float = Field(default=3.0, gt=1, description="기준일 거래량이 평균의 X배 이상이면 통과")


class VolumeSurgeFilterNode(FilterNode):
    """기준일 거래량이 직전 N일 평균 거래량의 multiplier배 이상인 종목만 통과시킨다.

    기준일은 MVP 0/1에서 ``_today()``; Phase 2에서 ExecutionContext.reference_time으로 교체.
    직전 N일 평균이 0인 종목(거래정지 등)은 multiplier 비교가 무의미하므로 skip.
    """

    type_name = "volume_surge_filter"
    display_name = "거래량 급증"
    Params = VolumeSurgeFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        lookback_days = self.params.avg_period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.avg_period + 1:
                continue
            last_volume = group.iloc[-1]["volume"]
            prior_avg = group.iloc[-(self.params.avg_period + 1) : -1]["volume"].mean()
            if prior_avg <= 0:
                continue
            if last_volume >= prior_avg * self.params.multiplier:
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class _InvestorNetBuyFilterParams(ParamsBase):
    consecutive_days: int = Field(default=3, ge=1, description="기준일 포함 직전 N일 연속 순매수")
    min_amount: int = Field(default=0, ge=0, description="일별 최소 순매수 금액 (원)")


class _InvestorNetBuyFilterNode(FilterNode):
    """외국인/기관 순매수 노드의 공통 베이스. 구현체는 ``_investor_column``과
    type_name/display_name만 지정한다.

    데이터는 ``DataSource.get_investor_net_buy``에서 가져오며, FDR 어댑터는 미지원,
    PyKrx 어댑터는 KRX API 호환 시점에 동작.
    """

    _investor_column: ClassVar[str]
    Params = _InvestorNetBuyFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        lookback_days = self.params.consecutive_days * 2 + 14
        start = today - timedelta(days=lookback_days)
        investor = context.data_source.get_investor_net_buy(tickers, start, today)

        col = self._investor_column
        passed: list[str] = []
        for ticker in tickers:
            group = investor[investor["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.consecutive_days:
                continue
            last_n = group.iloc[-self.params.consecutive_days :]
            if (last_n[col] >= self.params.min_amount).all() and (last_n[col] > 0).all():
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class ForeignNetBuyFilterNode(_InvestorNetBuyFilterNode):
    type_name = "foreign_net_buy_filter"
    display_name = "외국인 순매수"
    _investor_column: ClassVar[str] = "foreign_net_buy"


class InstitutionNetBuyFilterNode(_InvestorNetBuyFilterNode):
    type_name = "institution_net_buy_filter"
    display_name = "기관 순매수"
    _investor_column: ClassVar[str] = "institution_net_buy"


class MovingAverageAlignedFilterParams(ParamsBase):
    short: int = Field(default=5, ge=1, description="단기 이평선 기간 (영업일)")
    mid: int = Field(default=20, ge=1, description="중기 이평선 기간 (영업일)")
    long: int = Field(default=60, ge=1, description="장기 이평선 기간 (영업일)")

    @model_validator(mode="after")
    def _check_ordering(self):
        if not (self.short < self.mid < self.long):
            raise ValueError(
                f"Must satisfy short ({self.short}) < mid ({self.mid}) < long ({self.long})"
            )
        return self


class MovingAverageAlignedFilterNode(FilterNode):
    """단기/중기/장기 이평선이 정배열(MA_short > MA_mid > MA_long)된 종목을 통과시킨다.

    기준일 포함 직전 N일 종가 평균을 이평선으로 계산한다. 기준일은 ``_today()``.
    """

    type_name = "moving_average_aligned_filter"
    display_name = "이평선 정배열"
    Params = MovingAverageAlignedFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        lookback_days = self.params.long * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.long:
                continue
            closes = group["close"]
            ma_short = closes.iloc[-self.params.short :].mean()
            ma_mid = closes.iloc[-self.params.mid :].mean()
            ma_long = closes.iloc[-self.params.long :].mean()
            if ma_short > ma_mid > ma_long:
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class NDayHighFilterParams(ParamsBase):
    period: int = Field(default=60, ge=2, description="직전 N일 신고가 비교 기간")
    tolerance_pct: float = Field(
        default=0.0, ge=0, description="신고가 대비 X% 이내까지 허용 (0이면 정확한 돌파만)"
    )


class NDayHighFilterNode(FilterNode):
    """기준일 종가가 직전 N일 최고가(또는 그 X% 이내)를 돌파한 종목을 통과시킨다.

    직전 N일 = 기준일 제외한 이전 N개 영업일. ``tolerance_pct`` > 0이면 신고가 근처
    (max(high) * (1 - tolerance_pct/100) 이상) 종목도 함께 통과.
    """

    type_name = "n_day_high_filter"
    display_name = "N일 신고가"
    Params = NDayHighFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        lookback_days = self.params.period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.period + 1:
                continue
            last_close = group.iloc[-1]["close"]
            prior = group.iloc[-(self.params.period + 1) : -1]
            max_high = prior["high"].max()
            threshold = max_high * (1 - self.params.tolerance_pct / 100)
            if last_close >= threshold:
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class MarketCapRangeFilterParams(ParamsBase):
    min_marketcap: int | None = Field(
        default=None, ge=0, description="최소 시가총액 (원). None이면 하한 없음."
    )
    max_marketcap: int | None = Field(
        default=None, ge=0, description="최대 시가총액 (원). None이면 상한 없음."
    )

    @model_validator(mode="after")
    def _check_bounds(self):
        if self.min_marketcap is None and self.max_marketcap is None:
            raise ValueError("At least one of min_marketcap or max_marketcap must be set")
        if (
            self.min_marketcap is not None
            and self.max_marketcap is not None
            and self.min_marketcap > self.max_marketcap
        ):
            raise ValueError(
                f"min_marketcap ({self.min_marketcap}) must be <= "
                f"max_marketcap ({self.max_marketcap})"
            )
        return self


class ScoreThresholdFilterParams(ParamsBase):
    column: str = Field(min_length=1, description="비교할 점수 컬럼 이름 (예: 'score_volume')")
    threshold: float = Field(description="이 값 이상이면 통과 (≥)")


class ScoreThresholdFilterNode(FilterNode):
    """입력 DataFrame의 ``column`` 값이 ``threshold`` 이상인 종목만 통과시킨다.

    NaN 값은 자동 탈락. Score 노드 출력을 받아 상/하위 컷오프할 때 사용.
    """

    type_name = "score_threshold_filter"
    display_name = "점수 임계값"
    Params = ScoreThresholdFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if self.params.column not in df.columns:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Input missing required column: {self.params.column!r}",
            )
        mask = (df[self.params.column] >= self.params.threshold).fillna(False)
        return df[mask].copy()


class MarketCapRangeFilterNode(FilterNode):
    """기준일 시가총액이 [min_marketcap, max_marketcap] 범위 내인 종목을 통과시킨다.

    시가총액은 ``DataSource.get_market_cap``으로 조회. 시총 데이터가 없는 종목
    (가령 신규 상장/거래정지)은 skip.
    """

    type_name = "market_cap_range_filter"
    display_name = "시가총액 범위"
    Params = MarketCapRangeFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        market_cap = context.data_source.get_market_cap(tickers, reference_date=today)
        # NOTE: market_cap의 reference_date도 ExecutionContext.now() 기준 — Backtest 모드의
        # Look-ahead bias 방지 ([ADR 0001]).
        cap_lookup = dict(zip(market_cap["ticker"], market_cap["market_cap"]))

        passed: list[str] = []
        for ticker in tickers:
            cap = cap_lookup.get(ticker)
            if cap is None:
                continue
            if self.params.min_marketcap is not None and cap < self.params.min_marketcap:
                continue
            if self.params.max_marketcap is not None and cap > self.params.max_marketcap:
                continue
            passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()
