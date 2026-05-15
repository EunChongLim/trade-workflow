"""Score 카테고리 노드 구현체.

모든 MVP=1 Score 노드는 공통 패턴을 따른다:
1. 각 종목의 raw 메트릭 계산 (데이터 부족 시 dict에서 제외 → NaN)
2. 모집단 내 ``raw_series.rank(pct=True) * 100`` → 0~100 점수
3. 입력 컬럼 보존 + 추가 컬럼 ``score_<kind>``

raw 계산 방식만 노드마다 다르며 마무리(랭킹 + 매핑)는 ``_PercentileScoreNode`` 베이스가 담당.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import date, timedelta
from typing import ClassVar

import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, ParamsBase, ScoreNode


def _today() -> date:
    """``date.today``를 모듈 경계로 노출 — 테스트에서 monkeypatch."""
    return date.today()


class _PercentileScoreNode(ScoreNode):
    """모집단 백분위 순위 패턴의 공통 베이스.

    하위 클래스는 ``_score_column`` 클래스 변수와 ``_compute_raw_values`` 메서드만
    구현하면 된다. 베이스가 데이터소스 체크, percentile rank, 컬럼 매핑, NaN 처리를 담당.
    """

    _score_column: ClassVar[str]

    @abstractmethod
    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        """종목별 raw 메트릭 dict을 반환. 데이터 부족 종목은 dict에서 제외(→ NaN)."""

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out[self._score_column] = pd.Series(dtype="float64")
            return out

        raw_values = self._compute_raw_values(df, context)
        raw_series = pd.Series(raw_values, dtype="float64")
        scores = raw_series.rank(pct=True) * 100
        out[self._score_column] = out["ticker"].map(scores.to_dict()).astype("float64")
        return out


class VolumeScoreParams(ParamsBase):
    avg_period: int = Field(default=20, ge=2, description="직전 N일 평균 거래량 산출 기간")


class VolumeScoreNode(_PercentileScoreNode):
    """기준일 거래량 / 직전 N일 평균 거래량 비율을 모집단 백분위 순위로 점수화.

    추가 컬럼: ``score_volume`` (0~100). 데이터 부족 또는 직전 평균이 0인 종목은 NaN.
    """

    type_name = "volume_score"
    display_name = "거래량 점수"
    Params = VolumeScoreParams
    _score_column: ClassVar[str] = "score_volume"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = _today()
        lookback_days = self.params.avg_period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        ratios: dict[str, float] = {}
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.avg_period + 1:
                continue
            last_volume = group.iloc[-1]["volume"]
            prior_avg = group.iloc[-(self.params.avg_period + 1) : -1]["volume"].mean()
            if prior_avg <= 0:
                continue
            ratios[ticker] = float(last_volume) / float(prior_avg)
        return ratios


class MomentumScoreParams(ParamsBase):
    period: int = Field(default=20, ge=1, description="N일 수익률 계산 기간 (영업일)")


class MomentumScoreNode(_PercentileScoreNode):
    """기준일 종가의 N일 수익률(``close_today / close_N전 - 1``)을 백분위 순위로 점수화.

    추가 컬럼: ``score_momentum`` (0~100). 데이터 부족 또는 기준 종가가 0/음수인 종목은 NaN.
    """

    type_name = "momentum_score"
    display_name = "모멘텀 점수"
    Params = MomentumScoreParams
    _score_column: ClassVar[str] = "score_momentum"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = _today()
        lookback_days = self.params.period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        returns: dict[str, float] = {}
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.period + 1:
                continue
            last_close = float(group.iloc[-1]["close"])
            base_close = float(group.iloc[-(self.params.period + 1)]["close"])
            if base_close <= 0:
                continue
            returns[ticker] = last_close / base_close - 1.0
        return returns


class DemandScoreParams(ParamsBase):
    period: int = Field(default=5, ge=1, description="기준일 포함 직전 N일 누적 순매수 기간")
    weight_foreign: float = Field(default=1.0, ge=0, description="외국인 누적 가중치")
    weight_institution: float = Field(default=1.0, ge=0, description="기관 누적 가중치")


class DemandScoreNode(_PercentileScoreNode):
    """직전 N일 외국인+기관 순매수 가중합을 백분위 순위로 점수화.

    raw = ``weight_foreign * Σforeign_net_buy + weight_institution * Σinstitution_net_buy``.
    가중치 0이면 해당 측 무시. 추가 컬럼: ``score_demand`` (0~100). 데이터 부족 종목은 NaN.
    """

    type_name = "demand_score"
    display_name = "수급 점수"
    Params = DemandScoreParams
    _score_column: ClassVar[str] = "score_demand"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = _today()
        lookback_days = self.params.period * 2 + 14
        start = today - timedelta(days=lookback_days)
        investor = context.data_source.get_investor_net_buy(tickers, start, today)

        weighted: dict[str, float] = {}
        for ticker in tickers:
            group = investor[investor["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.period:
                continue
            last_n = group.iloc[-self.params.period :]
            foreign_sum = float(last_n["foreign_net_buy"].sum())
            inst_sum = float(last_n["institution_net_buy"].sum())
            weighted[ticker] = (
                self.params.weight_foreign * foreign_sum
                + self.params.weight_institution * inst_sum
            )
        return weighted
