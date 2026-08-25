"""Score 카테고리 노드 구현체.

모든 MVP=1 Score 노드는 공통 패턴을 따른다:
1. 각 종목의 raw 메트릭 계산 (데이터 부족 시 dict에서 제외 → NaN)
2. 모집단 내 ``raw_series.rank(pct=True) * 100`` → 0~100 점수
3. 입력 컬럼 보존 + 추가 컬럼 ``score_<kind>``

raw 계산 방식만 노드마다 다르며 마무리(랭킹 + 매핑)는 ``_PercentileScoreNode`` 베이스가 담당.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import timedelta
from typing import ClassVar, Literal

import pandas as pd
from pydantic import Field, model_validator

from ..base import ALL_TIMEFRAMES, ExecutionContext, ParamsBase, ScoreNode
from ..lookback import load_bars
from ..errors import NodeContractError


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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"
    _score_column: ClassVar[str] = "score_volume"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = context.now()
        lookback_days = self.params.avg_period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = load_bars(context, tickers, bars=self.params.avg_period + 1, daily_start=start)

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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"
    _score_column: ClassVar[str] = "score_momentum"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = context.now()
        lookback_days = self.params.period * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = load_bars(context, tickers, bars=self.params.period + 1, daily_start=start)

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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = DemandScoreParams
    _score_column: ClassVar[str] = "score_demand"

    def _compute_raw_values(
        self, df: pd.DataFrame, context: ExecutionContext
    ) -> dict[str, float]:
        tickers = df["ticker"].tolist()
        today = context.now()
        lookback_days = self.params.period * 2 + 14
        start = today - timedelta(days=lookback_days)
        investor = context.data_source.get_investor_net_buy(tickers, start, today)
        # KIS inquire-investor는 요청 시점 기준 최근 ~20영업일만 응답(ADR 0004).
        # 기준일이 그 범위 밖이면 모든 종목이 빈 결과 → score_demand 전부 NaN →
        # TotalScore 가중합 NaN 전파 → ScoreThreshold 빈 결과로 *조용히 실패*.
        # 사용자가 원인을 알 수 없으니 fail-fast로 표면화.
        if len(investor) == 0:
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    "수급 점수: 외국인/기관 순매수 데이터를 받지 못했습니다. "
                    f"기준일 {today.isoformat()}이 KIS API 응답 범위 밖일 가능성이 "
                    "큽니다. KIS inquire-investor는 요청 시점 기준 최근 ~20영업일만 "
                    "제공 — 백테스트가 그보다 과거 시점이면 사용 불가합니다. 해결: "
                    "(1) 기준일을 최근으로 옮기거나, "
                    "(2) 종합점수(total_score) weights에서 score_demand 제외."
                ),
            )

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


class TotalScoreParams(ParamsBase):
    weights: dict[str, float] = Field(
        description=(
            '입력의 score_* 컬럼별 가중치. 예: {"score_volume": 0.5, '
            '"score_momentum": 0.3, "score_demand": 0.2}'
        ),
    )

    @model_validator(mode="after")
    def _validate(self) -> "TotalScoreParams":
        if not self.weights:
            raise ValueError("TotalScoreParams.weights must be non-empty")
        return self


class TotalScoreNode(ScoreNode):
    """입력 DataFrame의 score_* 컬럼들을 가중합하여 ``score_total`` 컬럼 추가.

    누락 컬럼은 NodeContractError. NaN은 그대로 전파(``skipna=False``).
    가중합이지 백분위 순위가 아님 — 절대값으로 비교 가능.
    """

    type_name = "total_score"
    display_name = "종합 점수"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = TotalScoreParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        weights = self.params.weights
        missing = [col for col in weights if col not in df.columns]
        if missing:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"input missing score columns: {sorted(missing)}",
            )
        out = df.copy()
        cols = list(weights.keys())
        w_series = pd.Series(weights, dtype="float64")
        weighted = df[cols].astype("float64").mul(w_series, axis=1)
        out["score_total"] = weighted.sum(axis=1, skipna=False)
        return out


_INDEX_CODES = {"KOSPI": "0001", "KOSDAQ": "1001"}


def _period_return(ohlcv: pd.DataFrame, period: int) -> float | None:
    """``date`` 컬럼이 있는 OHLCV에서 N일 수익률(``close_last / close_{N전} - 1``).

    데이터가 ``period + 1`` 행 미만이거나 기준 종가가 0 이하면 None.
    """
    if len(ohlcv) < period + 1:
        return None
    g = ohlcv.sort_values("date")
    last_close = float(g.iloc[-1]["close"])
    base_close = float(g.iloc[-(period + 1)]["close"])
    if base_close <= 0:
        return None
    return last_close / base_close - 1.0


class RelativeStrengthScoreParams(ParamsBase):
    index: Literal["KOSPI", "KOSDAQ"] = Field(
        default="KOSPI", description="상대강도 비교 기준 지수"
    )
    period: int = Field(default=20, ge=1, description="N일 수익률 계산 기간 (영업일)")


class RelativeStrengthScoreNode(ScoreNode):
    """종목의 *지수 대비* N일 수익률 스프레드를 점수화 (지수 대비 상대강도).

    ``score_rel_strength = 종목 N일 수익률 − 지수 N일 수익률`` (fraction). 부호가 의미:
    **> 0 = 시장(지수) 아웃퍼폼, < 0 = 언더퍼폼**. 모집단 백분위가 아니라 *절대 스프레드*라
    ``TotalScore``처럼 절대값 비교·``ScoreThreshold(≥ 0)`` 페어가 가능하다. (모멘텀 점수는
    절대 수익률이라 '시장 덕에 오른' 종목을 못 가르지만, 본 노드는 시장과의 격차로 가른다.)
    종목/지수 데이터 부족 시 NaN.
    """

    type_name = "relative_strength_score"
    display_name = "상대강도 점수"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = RelativeStrengthScoreParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out["score_rel_strength"] = pd.Series(dtype="float64")
            return out

        period = self.params.period
        today = context.now()
        start = today - timedelta(days=period * 2 + 14)

        index_code = _INDEX_CODES[self.params.index]
        index_df = context.data_source.get_index_ohlcv(index_code, start, today)
        index_return = _period_return(index_df, period)

        spreads: dict[str, float] = {}
        if index_return is not None:
            tickers = df["ticker"].tolist()
            ohlcv = context.data_source.get_ohlcv(tickers, start, today)
            for ticker in tickers:
                group = ohlcv[ohlcv["ticker"] == ticker]
                stock_return = _period_return(group, period)
                if stock_return is None:
                    continue
                spreads[ticker] = stock_return - index_return

        out["score_rel_strength"] = out["ticker"].map(spreads).astype("float64")
        return out


def _return_volatility(ohlcv: pd.DataFrame, period: int) -> float | None:
    """``date`` 컬럼이 있는 OHLCV에서 최근 N개 일간 수익률의 표본표준편차(ddof=1).

    종가 ``period + 1``개에서 일간 수익률 ``period``개를 만들어 표준편차를 낸다.
    데이터가 ``period + 1`` 행 미만이거나 사용 구간 종가에 0 이하가 있으면 None.
    """
    if len(ohlcv) < period + 1:
        return None
    g = ohlcv.sort_values("date")
    closes = g["close"].astype("float64").iloc[-(period + 1) :]
    if (closes <= 0).any():
        return None
    returns = closes.pct_change().dropna()
    return float(returns.std(ddof=1))


class VolatilityScoreParams(ParamsBase):
    period: int = Field(
        default=20,
        ge=2,
        description="일간 수익률 표준편차 계산 기간 (영업일, 수익률 N개)",
    )


class VolatilityScoreNode(ScoreNode):
    """종목의 일간 수익률 표준편차를 *부호 반전*해 점수화 (저변동성 우대).

    ``score_volatility = −stdev(최근 period개 일간 수익률)`` (표본, ddof=1). 부호가 의미:
    **변동성이 낮을수록 0에 가까운 높은 점수, 높을수록 더 음수.** 모집단 백분위가 아니라
    *절대 변동성*이라 ``TotalScore``처럼 절대값 비교·``ScoreThreshold(≥ −X)``(= 일간
    변동성 X 이하) 페어가 가능하다. 전황 매매 2기준 중 ②리스크('변동성 낮은 중대형주여야
    비중을 실을 수 있다', 책 p143·p153)를 선정 단계에서 자동화한다. 종목 데이터가
    ``period + 1`` 행 미만이거나 종가에 0 이하가 있으면 NaN.
    """

    type_name = "volatility_score"
    display_name = "변동성 점수"
    Params = VolatilityScoreParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out["score_volatility"] = pd.Series(dtype="float64")
            return out

        period = self.params.period
        today = context.now()
        start = today - timedelta(days=period * 2 + 14)

        tickers = df["ticker"].tolist()
        ohlcv = load_bars(context, tickers, bars=period + 1, daily_start=start)

        scores: dict[str, float] = {}
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker]
            vol = _return_volatility(group, period)
            if vol is None:
                continue
            scores[ticker] = -vol

        out["score_volatility"] = out["ticker"].map(scores).astype("float64")
        return out


class VolatilityRatioScoreParams(ParamsBase):
    short_period: int = Field(
        default=5, ge=2, description="현재(단기) 변동성 기간 (영업일, 수익률 N개)"
    )
    long_period: int = Field(
        default=20, ge=2, description="평소(장기) 변동성 기간 (영업일, 수익률 N개)"
    )

    @model_validator(mode="after")
    def _validate(self) -> "VolatilityRatioScoreParams":
        if self.long_period <= self.short_period:
            raise ValueError("long_period must be greater than short_period")
        return self


class VolatilityRatioScoreNode(ScoreNode):
    """현재(단기) 변동성 ÷ 평소(장기) 변동성 비율을 점수화 (변동성 수축/이탈).

    ``score_volatility_ratio = stdev(최근 short_period 수익률) / stdev(최근 long_period 수익률)``
    (둘 다 표본 ddof=1). **비율 < 1 = 수축**(최근이 평소보다 잠잠 → 눌림 진입 신호),
    **비율 > N = 이탈**(최근이 평소보다 격함 → 청산/watchlist 퇴출 신호). 모집단 백분위가
    아니라 *절대 비율*이라 ``ScoreThreshold`` 페어가 가능하다 (02 변동성 점수와 같은 철학,
    한 노드로 진입 수축·청산 이탈·watchlist 퇴출 3곳 공용). 종목 데이터가 부족하거나
    평소 변동성이 0이면 NaN.
    """

    type_name = "volatility_ratio_score"
    display_name = "변동성 비율 점수"
    Params = VolatilityRatioScoreParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out["score_volatility_ratio"] = pd.Series(dtype="float64")
            return out

        short = self.params.short_period
        long_ = self.params.long_period
        today = context.now()
        start = today - timedelta(days=long_ * 2 + 14)

        tickers = df["ticker"].tolist()
        ohlcv = load_bars(context, tickers, bars=long_ + 1, daily_start=start)

        ratios: dict[str, float] = {}
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker]
            current = _return_volatility(group, short)
            baseline = _return_volatility(group, long_)
            if current is None or baseline is None or baseline <= 0:
                continue
            ratios[ticker] = current / baseline

        out["score_volatility_ratio"] = out["ticker"].map(ratios).astype("float64")
        return out


class SizeWeightScoreParams(ParamsBase):
    target_volatility: float = Field(
        default=0.02,
        gt=0,
        description=(
            "목표 일간 변동성(분수). 배율 = clamp(목표 ÷ 종목변동성, [floor, cap]). "
            "기본 0.02 = 2%. 종목 변동성이 이보다 낮으면 배율 > 1(큰 비중)."
        ),
    )
    floor: float = Field(
        default=0.5,
        gt=0,
        description="배율 하한. 고변동성 종목의 최소 비중 배율 (과소 비중 방지).",
    )
    cap: float = Field(
        default=2.0,
        gt=0,
        description="배율 상한. 저변동성 종목의 최대 비중 배율 (과집중 방지).",
    )
    period: int = Field(
        default=20,
        ge=2,
        description="일간 수익률 표준편차 계산 기간 (영업일, 수익률 N개)",
    )

    @model_validator(mode="after")
    def _validate(self) -> "SizeWeightScoreParams":
        if self.floor > self.cap:
            raise ValueError("floor must be <= cap")
        return self


class SizeWeightScoreNode(ScoreNode):
    """종목 일간 변동성에 *반비례*하는 비중 배율을 산출 (변동성 반비례 sizing).

    ``weight_size = clamp(target_volatility ÷ stdev(최근 period개 일간 수익률), [floor, cap])``.
    저변동성 종목일수록 배율이 커진다(전황 "저변동성 큰 비중", 책 p143·p153). 균등몫
    (자본 ÷ max_positions)에 엔진(``decide_qty``)이 이 배율을 곱한다 — 종목 독립이라 "비중
    합 1" 정규화 집합이 불필요(ADR 0008 슬라이스 4). 배율 산출=노드 / 자본 곱하기=엔진
    경계. 미배선/NaN 시 엔진은 배율 1.0(균등)으로 폴백. 종목 데이터가 ``period + 1`` 행
    미만이거나 종가에 0 이하가 있거나 변동성이 0이면 NaN.
    """

    type_name = "size_weight_score"
    display_name = "비중 배율 (변동성 반비례)"
    Params = SizeWeightScoreParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out["weight_size"] = pd.Series(dtype="float64")
            return out

        period = self.params.period
        target = self.params.target_volatility
        floor = self.params.floor
        cap = self.params.cap
        today = context.now()
        start = today - timedelta(days=period * 2 + 14)

        tickers = df["ticker"].tolist()
        ohlcv = load_bars(context, tickers, bars=period + 1, daily_start=start)

        weights: dict[str, float] = {}
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker]
            vol = _return_volatility(group, period)
            if vol is None or vol <= 0:
                continue
            weights[ticker] = min(cap, max(floor, target / vol))

        out["weight_size"] = out["ticker"].map(weights).astype("float64")
        return out


class RegimeWeightScoreParams(ParamsBase):
    index: Literal["KOSPI", "KOSDAQ"] = Field(
        default="KOSPI", description="시황 추세를 판정할 기준 지수"
    )
    short: int = Field(default=20, ge=2, description="단기 이동평균 (영업일, 20일선)")
    mid: int = Field(default=60, ge=2, description="중기 이동평균 (영업일)")
    long: int = Field(default=120, ge=2, description="장기 이동평균 (영업일)")
    regime1_weight: float = Field(
        default=1.0,
        ge=0.0,
        description="1번 구간(정배열 short>mid>long = 자산증식) 비중 배율",
    )
    regime2_weight: float = Field(
        default=0.8,
        ge=0.0,
        description="2번 구간(20일선 위·정배열 아님 = 수익) 비중 배율",
    )
    regime3_weight: float = Field(
        default=0.0,
        ge=0.0,
        description="3번 구간(20일선 아래 = 계좌보존) 비중 배율 — 게이트와 중복 안전망",
    )

    @model_validator(mode="after")
    def _validate(self) -> "RegimeWeightScoreParams":
        if not (self.short < self.mid < self.long):
            raise ValueError(
                f"Must satisfy short ({self.short}) < mid ({self.mid}) < long ({self.long})"
            )
        return self


class RegimeWeightScoreNode(ScoreNode):
    """지수 3구간(전황 시황)에 따른 *시장 와이드* 비중 배율을 산출.

    책 시황: 지수 추세는 "비중과 매수 타점 조정의 기준". 3구간 — 1번(정배열
    20>60>120 = 자산증식) / 2번(20일선 위 = 수익) / 3번(20일선 아래 = 계좌보존).
    각 구간 배율을 ``weight_regime`` 컬럼에 *전 종목 동일* 값으로 부여(시장 전체
    1개 상태) — 엔진이 균등몫에 곱한다(``_weight_multiplier``가 ``weight_size`` 등
    다른 ``weight_*``와 함께 곱). 배율은 축소 전용(≤1.0)이 전황 정체성 —
    ``size_weight_score``가 변동성 기반 증폭을 담당하고 시황은 약세 국면 *사전
    노출 축소*만 맡아 이중 증폭을 피한다.

    MA는 정배열 필터(``moving_average_aligned_filter``)와 동일하게 기준일 포함 직전
    N일 종가 평균. 판정 우선순위: 종가 < 20MA → 3번 / 20MA>60MA>120MA → 1번 /
    else → 2번. look-ahead 0(지수 OHLCV 끝날짜=기준일까지만).

    ⚠️ 3번 *진입 OFF* 는 게이트(``market_trend_filter`` direction=above)가 담당한다 —
    이 노드의 ``regime3_weight``는 게이트와 병용 시 중복 안전망일 뿐, 게이트 없이
    단독 쓰면 0.0이 ``_weight_multiplier`` 폴백(비양수→1.0)으로 흡수돼 3번 OFF가
    보장되지 않는다(게이트 병용 전제). 데이터 부족(< long) 시 NaN → 엔진 폴백
    1.0(균등). DataSource 미주입 시 RuntimeError.
    """

    type_name = "regime_weight_score"
    display_name = "시황 구간 배율 (지수 3구간)"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = RegimeWeightScoreParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        out = df.copy()
        if len(df) == 0:
            out["weight_regime"] = pd.Series(dtype="float64")
            return out

        today = context.now()
        lookback_days = self.params.long * 2 + 14
        start = today - timedelta(days=lookback_days)
        index_code = _INDEX_CODES[self.params.index]
        idx = context.data_source.get_index_ohlcv(index_code, start, today)

        out["weight_regime"] = self._regime_weight(idx)
        return out

    def _regime_weight(self, idx: pd.DataFrame) -> float:
        """지수 일봉으로 3구간 판정 → 배율. 데이터 부족 시 NaN(엔진 폴백)."""
        if len(idx) < self.params.long:
            return float("nan")
        closes = idx.sort_values("date")["close"].astype("float64")
        current = float(closes.iloc[-1])
        ma_short = float(closes.iloc[-self.params.short :].mean())
        ma_mid = float(closes.iloc[-self.params.mid :].mean())
        ma_long = float(closes.iloc[-self.params.long :].mean())
        if current < ma_short:
            return self.params.regime3_weight
        if ma_short > ma_mid > ma_long:
            return self.params.regime1_weight
        return self.params.regime2_weight
