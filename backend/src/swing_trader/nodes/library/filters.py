"""Filter 카테고리 노드 구현체."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, ClassVar, Literal

import pandas as pd
from pydantic import Field, model_validator

from ..base import ALL_TIMEFRAMES, ExecutionContext, FilterNode, ParamsBase
from ..lookback import load_bars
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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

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
        ohlcv = load_bars(context, tickers, bars=self.params.box_period + 1, daily_start=start)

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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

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
        ohlcv = load_bars(context, tickers, bars=self.params.avg_period + 1, daily_start=start)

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


class MarketTrendFilterParams(ParamsBase):
    index: Literal["KOSPI", "KOSDAQ"] = Field(
        default="KOSPI", description="추세 판단 기준 지수"
    )
    ma_period: int = Field(default=50, ge=2, description="직전 N영업일 이동평균 기간")
    direction: Literal["above", "below"] = Field(
        default="above",
        description="기준일 지수 close가 MA *위*(above)/*아래*(below)일 때 입력 통과",
    )


_INDEX_LABEL_TO_KIS_CODE = {"KOSPI": "0001", "KOSDAQ": "1001"}


@dataclass(frozen=True)
class MarketTrendVerdict:
    """시황 게이트 1회 판정 — 통과 여부 + **사람이 읽을 근거**.

    노드는 ``passes``만 쓰지만 조종석은 "왜 열렸나/닫혔나"를 그대로 보여 준다.
    두 곳이 같은 함수를 부르므로 화면의 판정과 계좌에서 도는 판정이 갈리지
    않는다 — 조종석이 이 규칙을 자기 식으로 다시 적으면 그 순간 진실이 둘이 된다.
    """

    passes: bool
    index: str
    ma_period: int
    direction: str
    close: float | None
    ma: float | None
    reason: str


def evaluate_market_trend(
    *,
    index: str,
    ma_period: int,
    direction: str,
    data_source: Any,
    today: date,
) -> MarketTrendVerdict:
    """지수 close vs 직전 ``ma_period``영업일 이동평균 — 시장 와이드 게이트 판정.

    데이터 부족은 **차단**이 안전 기본값이다(의심스러운 신호로 진입 금지).
    그때도 ``reason``으로 "부족해서 막았다"를 남긴다 — 조용한 차단 금지.
    """
    code = _INDEX_LABEL_TO_KIS_CODE[index]
    lookback_days = ma_period * 2 + 14
    idx = data_source.get_index_ohlcv(code, today - timedelta(days=lookback_days), today)
    if len(idx) < ma_period + 1:
        return MarketTrendVerdict(
            passes=False,
            index=index,
            ma_period=ma_period,
            direction=direction,
            close=None,
            ma=None,
            reason=(
                f"{index} 지수 일봉이 {ma_period + 1}일치에 못 미칩니다 "
                f"({len(idx)}일) — 판단 불가라 진입을 막습니다."
            ),
        )
    idx = idx.sort_values("date")
    close = float(idx.iloc[-1]["close"])
    ma = float(idx.iloc[-(ma_period + 1) : -1]["close"].mean())
    passes = close > ma if direction == "above" else close < ma
    side = "위" if close > ma else "아래"
    want = "위" if direction == "above" else "아래"
    reason = (
        f"{index}가 {ma_period}일선 {side} "
        f"(종가 {close:,.2f} / {ma_period}일선 {ma:,.2f}) — "
        f"게이트 조건은 '{want}'라 {'열림' if passes else '닫힘'}"
    )
    return MarketTrendVerdict(
        passes=passes,
        index=index,
        ma_period=ma_period,
        direction=direction,
        close=close,
        ma=ma,
        reason=reason,
    )


class MarketTrendFilterNode(FilterNode):
    """*시장 와이드* 추세 조건이 충족되면 입력을 그대로 통과, 아니면 전부 차단.

    KOSPI/KOSDAQ 지수의 기준일 close와 직전 ``ma_period``영업일 close 평균을
    비교한다. 종목 단위 분기 없음 — 시장 전체 진입을 막거나 여는 게이트.
    *시장 함정*(2024 강세장에서 진입 시그널 0건) 해소가 동기 (가설 1·3 분석).
    """

    type_name = "market_trend_filter"
    display_name = "시장 추세"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = MarketTrendFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        if len(df) == 0:
            return df.iloc[0:0].copy()

        # 판정은 ``evaluate_market_trend`` 한 곳에만 있다 — 조종석의 시황 게이트
        # 표시가 같은 함수를 부르므로 화면과 계좌가 다른 판정을 볼 수 없다.
        # (ma_period영업일 보장을 위한 calendar 여유도 그 함수가 갖는다.)
        verdict = evaluate_market_trend(
            index=self.params.index,
            ma_period=self.params.ma_period,
            direction=self.params.direction,
            data_source=context.data_source,
            today=context.now(),
        )
        return df.copy() if verdict.passes else df.iloc[0:0].copy()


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
    """외국인이 최근 ``consecutive_days``일 연속 순매수하고, 그 기간 매일
    순매수 금액이 ``min_amount`` 이상인 종목만 통과시키는 Filter.

    외국인 수급이 꾸준히 유입되는 종목을 발굴할 때 사용. 데이터는 KRX 회원
    인증이 필요하다 (미인증 시 첫 호출에서 안내 에러).
    """

    type_name = "foreign_net_buy_filter"
    display_name = "외국인 순매수"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    _investor_column: ClassVar[str] = "foreign_net_buy"


class InstitutionNetBuyFilterNode(_InvestorNetBuyFilterNode):
    """기관이 최근 ``consecutive_days``일 연속 순매수하고, 그 기간 매일
    순매수 금액이 ``min_amount`` 이상인 종목만 통과시키는 Filter.

    기관 수급이 꾸준히 유입되는 종목을 발굴할 때 사용. 데이터는 KRX 회원
    인증이 필요하다 (미인증 시 첫 호출에서 안내 에러).
    """

    type_name = "institution_net_buy_filter"
    display_name = "기관 순매수"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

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
        ohlcv = load_bars(context, tickers, bars=self.params.long, daily_start=start)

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


class MovingAverageSlopeFilterParams(ParamsBase):
    ma_period: int = Field(default=120, ge=2, description="기울기를 볼 이동평균 기간 (영업일)")
    slope_period: int = Field(
        default=20, ge=1, description="이동평균을 며칠 전 값과 비교해 기울기를 낼지 (영업일)"
    )
    min_slope_pct: float = Field(
        default=0.0,
        description=(
            "이동평균 변화율 임계 (%, 초과 시 통과). 0이면 우상향만, "
            "양수면 횡보 보류 강화 — 임시값, 2차 백테스트로 최적화."
        ),
    )


class MovingAverageSlopeFilterNode(FilterNode):
    """``ma_period``일 이동평균의 최근 ``slope_period`` 변화율이 임계 초과인 종목만 통과.

    변화율 = (MA_기준일 − MA_{slope_period전}) / MA_{slope_period전}. 이 값이
    ``min_slope_pct/100``을 초과하면 통과. 전황의 "120일선이 횡보하면 시세 연속성이
    없으니 보류"(추세.txt)를 정량화 — 정배열(MovingAverageAligned)과 조합해 ①을 이룬다.
    데이터가 ``ma_period + slope_period``에 못 미치거나 과거 MA가 0 이하면 탈락.
    """

    type_name = "moving_average_slope_filter"
    display_name = "이평선 기울기"
    Params = MovingAverageSlopeFilterParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        lookback_days = (self.params.ma_period + self.params.slope_period) * 2 + 14
        start = today - timedelta(days=lookback_days)
        ohlcv = load_bars(context, tickers, bars=self.params.ma_period + self.params.slope_period, daily_start=start)

        threshold = self.params.min_slope_pct / 100.0
        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            ma = group["close"].astype("float64").rolling(self.params.ma_period).mean()
            if len(ma) < self.params.slope_period + 1:
                continue
            ma_now = ma.iloc[-1]
            ma_past = ma.iloc[-(self.params.slope_period + 1)]
            if pd.isna(ma_now) or pd.isna(ma_past) or ma_past <= 0:
                continue
            slope = (ma_now - ma_past) / ma_past
            if slope > threshold:
                passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class SectorTrendFilterParams(ParamsBase):
    short: int = Field(
        default=60, ge=1, description="단기 이평 기간(영업일). 정배열 short>long."
    )
    long: int = Field(default=120, ge=1, description="장기 이평 기간(영업일).")
    require_slope: bool = Field(
        default=True, description="장기선 우상향(기울기 > min_slope_pct) 요구 여부."
    )
    slope_period: int = Field(
        default=20, ge=1, description="장기선 기울기 비교 기간(영업일)."
    )
    min_slope_pct: float = Field(
        default=0.0,
        description="장기선 변화율 임계(%, 초과 시 통과). 0이면 우상향만 — 임시값→2차.",
    )

    @model_validator(mode="after")
    def _validate(self) -> "SectorTrendFilterParams":
        if self.short >= self.long:
            raise ValueError("short must be less than long")
        return self


class SectorTrendFilterNode(FilterNode):
    """종목이 속한 *업종지수*가 short/long(기본 60/120) 정배열+우상향이면 통과 (⑤ 섹터 추세).

    입력 종목 → ``get_industry``(.mst)로 업종 코드 → 고유 업종지수 ``get_index_ohlcv`` →
    short일선 > long일선(정배열) + (``require_slope``면 long선 우상향 기울기) → 그 조건을
    만족하는 업종에 속한 종목만 통과. 개별 종목이 아니라 그 종목의 *업종 전체*가 추세인지를
    본다(설계 §3.2). 업종 미상·데이터 부족 업종 종목은 보수적 탈락. 업종지수는 KIS 업종지수
    (``get_index_ohlcv``, MRKT_DIV="U") — 종목 이평이 아니다. 업종 단위로 1회 판정(종목 수와
    무관하게 고유 업종 수만큼만 지수 조회).
    """

    type_name = "sector_trend_filter"
    display_name = "섹터 추세"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = SectorTrendFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        if len(df) == 0:
            return df.iloc[0:0].copy()

        ds = context.data_source
        tickers = df["ticker"].tolist()
        ind = ds.get_industry(tickers)
        ind_by = dict(zip(ind["ticker"], ind["industry_code"]))
        codes = set(ind_by.values())
        if not codes:
            return df.iloc[0:0].copy()

        today = context.now()
        span = self.params.long + (
            self.params.slope_period if self.params.require_slope else 0
        )
        start = today - timedelta(days=span * 2 + 14)

        trending: set[str] = set()
        for code in codes:
            idx = ds.get_index_ohlcv(code, start, today)
            if self._is_trending(idx):
                trending.add(code)

        passed = [t for t in tickers if ind_by.get(t) in trending]
        return df[df["ticker"].isin(passed)].copy()

    def _is_trending(self, idx: pd.DataFrame) -> bool:
        need = self.params.long + (
            self.params.slope_period if self.params.require_slope else 0
        )
        if len(idx) < need:
            return False  # 데이터 부족 — 보수적 탈락
        closes = idx.sort_values("date")["close"].astype("float64")
        ma_short = closes.rolling(self.params.short).mean()
        ma_long = closes.rolling(self.params.long).mean()
        s_now = ma_short.iloc[-1]
        l_now = ma_long.iloc[-1]
        if pd.isna(s_now) or pd.isna(l_now) or not (s_now > l_now):
            return False  # 정배열 아님
        if not self.params.require_slope:
            return True
        l_past = ma_long.iloc[-(self.params.slope_period + 1)]
        if pd.isna(l_past) or l_past <= 0:
            return False
        slope = (l_now - l_past) / l_past
        return slope > self.params.min_slope_pct / 100.0


class SectorMomentumFilterParams(ParamsBase):
    period: int = Field(
        default=20, ge=1, description="업종지수 상승률 측정 기간(영업일). 임시값→2차."
    )
    top_n: int = Field(
        default=3, ge=1, description="통과시킬 상위 업종 수(상승률 순위). 임시값→2차."
    )


class SectorMomentumFilterNode(FilterNode):
    """전체 시장 업종 중 상승률 상위 ``top_n`` 업종에 속한 종목만 통과 (④ 업종 쏠림).

    시장 전체 업종(``get_all_tickers``→``get_industry`` 고유 업종)의 업종지수 ``period``일
    수익률을 순위 매겨 상위 ``top_n`` 업종을 고르고, 입력 종목 중 그 업종에 속한 것만 통과.
    "시장에서 지금 주도하는 동네"를 본다(설계 §3.2; 절대 추세 ⑤와 달리 *상대 순위*).
    업종 미상·데이터 부족 업종 종목은 탈락. 동률은 업종 코드 오름차순으로 결정적(백테스트
    재현성). 1차 KOSPI 단독 모집단.
    """

    type_name = "sector_momentum_filter"
    display_name = "섹터 쏠림"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = SectorMomentumFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        from .scores import _period_return

        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        if len(df) == 0:
            return df.iloc[0:0].copy()

        ds = context.data_source
        in_ind = ds.get_industry(df["ticker"].tolist())
        in_by = dict(zip(in_ind["ticker"], in_ind["industry_code"]))
        if not in_by:
            return df.iloc[0:0].copy()

        # 전체 시장 업종 모집단 (1차 KOSPI). 고유 업종만 — get_industry가 미분류 제외.
        universe = ds.get_all_tickers(include_kosdaq=False)
        uni_ind = ds.get_industry(universe["ticker"].tolist())
        all_codes = sorted(set(uni_ind["industry_code"]))

        today = context.now()
        start = today - timedelta(days=self.params.period * 2 + 14)
        returns: dict[str, float] = {}
        for code in all_codes:
            r = _period_return(
                ds.get_index_ohlcv(code, start, today), self.params.period
            )
            if r is not None:
                returns[code] = r

        ranked = sorted(returns.items(), key=lambda kv: (-kv[1], kv[0]))
        top = {code for code, _ in ranked[: self.params.top_n]}
        passed = [t for t in df["ticker"].tolist() if in_by.get(t) in top]
        return df[df["ticker"].isin(passed)].copy()


class PriceVsMovingAverageFilterParams(ParamsBase):
    ma_period: int = Field(default=20, ge=2, description="이동평균 기간 (영업일)")
    direction: Literal["above", "below"] = Field(
        default="below",
        description="기준일 종가가 이동평균 *아래*(below=이탈/퇴출)/*위*(above)일 때 통과",
    )


class PriceVsMovingAverageFilterNode(FilterNode):
    """기준일 종가가 ``ma_period``일 이동평균 대비 ``direction``이면 통과.

    below = 종가 < MA(20일선 이탈 — watchlist 퇴출·보유 청산 신호), above = 종가 > MA.
    전황의 "일봉 20일선이 깨지면 조정이 길어지니 후보 강등"(트레이딩.txt)을 정량화.
    데이터가 ``ma_period`` 미만이면 탈락.
    """

    type_name = "price_vs_ma_filter"
    display_name = "종가 이평선 위치"
    Params = PriceVsMovingAverageFilterParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        today = context.now()
        start = today - timedelta(days=self.params.ma_period * 2 + 14)
        ohlcv = load_bars(context, tickers, bars=self.params.ma_period, daily_start=start)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.ma_period:
                continue
            closes = group["close"].astype("float64")
            ma = closes.iloc[-self.params.ma_period :].mean()
            last_close = float(closes.iloc[-1])
            if self.params.direction == "below":
                if last_close < ma:
                    passed.append(ticker)
            else:
                if last_close > ma:
                    passed.append(ticker)

        return df[df["ticker"].isin(passed)].copy()


class OverheatFilterParams(ParamsBase):
    enabled: bool = Field(
        default=True, description="False면 no-op(전체 통과). 설정 모달 토글용."
    )
    lookback_days: int = Field(
        default=20, ge=2, description="상승률 측정 기간(영업일)"
    )
    max_return_pct: float = Field(
        default=35.0,
        gt=0,
        description=(
            "최근 lookback_days 상승률이 이 값(%) 이상이면 과열로 제외. 기본 35 — "
            "책 '급등 후 끝물 경계'의 자동매매 코드화 백테스트 가설값(ADR 0008 슬7). "
            "책에 직접 나온 수치 아님·운영 고정값 아님(현 검증 기준값). A30=보수(30)."
        ),
    )


class OverheatFilterNode(FilterNode):
    """과열/끝물 종목 제외 — 최근 N일 상승률 과열(A 가설) 전용.

    전황 "거래량 동반 급등 후 끝물·고점 추격 금지"(추세·트레이딩.txt)를 자동매매로
    코드화. 최근 ``lookback_days`` 종가 상승률이 ``max_return_pct``% 이상이면 제외.
    ``enabled=False``면 no-op(전체 통과). 기준일 포함 직전 N일 종가로 계산
    (look-ahead 0). 데이터가 기간에 못 미치면 보수적 통과.

    ⚠️ ``max_return_pct`` 기본 35는 책에 직접 나온 값이 아니라 2023–24 다축 백테스트
    검증값(ADR 0008 슬7) — 운영 고정값 아닌 현 검증 기준값. 이격(B)·장기이격(C)·
    떨어지는칼날(E) 가설은 백테스트에서 폐기 → A 전용으로 정리(git 히스토리 보존).
    """

    type_name = "overheat_filter"
    display_name = "과열/끝물 제외"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = OverheatFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if not self.params.enabled:
            return df.copy()
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        p = self.params
        today = context.now()
        start = today - timedelta(days=p.lookback_days * 2 + 14)
        ohlcv = context.data_source.get_ohlcv(tickers, start, today)

        threshold = p.max_return_pct / 100.0
        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            closes = group["close"].astype("float64")
            if len(closes) <= p.lookback_days:
                passed.append(ticker)  # 데이터 부족 — 보수적 통과
                continue
            cur = float(closes.iloc[-1])
            past = float(closes.iloc[-(p.lookback_days + 1)])
            if past <= 0:
                passed.append(ticker)
                continue
            if (cur / past - 1.0) >= threshold:
                continue  # 과열 → 제외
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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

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
        ohlcv = load_bars(context, tickers, bars=self.params.period + 1, daily_start=start)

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
    threshold: float = Field(description="이 임계값과 비교 (comparison 방향)")
    comparison: Literal["gte", "lte"] = Field(
        default="gte",
        description="gte=임계 이상(≥) 통과, lte=임계 이하(≤) 통과 (예: 변동성 수축)",
    )


class ScoreThresholdFilterNode(FilterNode):
    """입력 DataFrame의 ``column`` 값을 ``threshold``와 ``comparison``으로 비교해 통과.

    comparison=gte(기본)는 임계 이상(≥), lte는 임계 이하(≤, 예: 변동성 수축
    비율<임계). NaN은 자동 탈락. Score 노드 출력을 상/하위 컷오프할 때 사용.
    """

    type_name = "score_threshold_filter"
    display_name = "점수 임계값"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ScoreThresholdFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if self.params.column not in df.columns:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Input missing required column: {self.params.column!r}",
            )
        col = df[self.params.column]
        if self.params.comparison == "lte":
            mask = (col <= self.params.threshold).fillna(False)
        else:
            mask = (col >= self.params.threshold).fillna(False)
        return df[mask].copy()


class MarketCapRangeFilterNode(FilterNode):
    """기준일(reference_time) 시가총액이 [min_marketcap, max_marketcap] 범위 내인
    종목을 통과시킨다.

    시가총액은 ``DataSource.get_market_cap``으로 조회 — 그 시점 기준 point-in-time
    값이라 백테스트에서도 look-ahead가 없다(정확도 모델은 ``get_market_cap`` docstring·
    ADR 0004 "추가 — 2026-05-22" 참조). 시총 데이터가 없는 종목(신규 상장 전·장기
    거래정지)은 skip.
    """

    type_name = "market_cap_range_filter"
    display_name = "시가총액 범위"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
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


class MarketCapSizeFilterParams(ParamsBase):
    sizes: list[Literal["large", "mid", "small"]] = Field(
        default=["large", "mid"],
        min_length=1,
        description=(
            "통과시킬 시가총액 규모 (large=대형/mid=중형/small=소형). "
            "기본 [large, mid] ≈ KOSPI200 근사"
        ),
    )


class MarketCapSizeFilterNode(FilterNode):
    """입력 종목 중 KRX 시가총액 규모가 ``sizes``에 속한 종목만 통과시킨다.

    규모 분류(대형/중형/소형)는 KIS 종목 마스터(.mst)에 내장돼 있어
    ``DataSource.get_market_cap_size``로 **API 호출 없이** 조회한다. '전체 시장'
    Source와 조합하면 KOSPI200을 노드 레시피로 근사한다(sizes=[large, mid]).
    규모 미분류(우선주/신규 등)·마스터에 없는 종목은 제외한다.

    주의(백테스트): 규모 분류는 현재 시점 KRX 기준이다(과거 시점 분류 아님).
    단 정밀 순위가 아닌 안정적 구간 분류라 look-ahead 영향은 작다. KIS는
    과거 시총·정확 KOSPI200 구성을 주지 못한다 (ADR 0004 2026-05-17 재개정).
    """

    type_name = "market_cap_size_filter"
    display_name = "시가총액 규모"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = MarketCapSizeFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )

        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()

        cap_size = context.data_source.get_market_cap_size(tickers)
        allowed = set(self.params.sizes)
        keep = set(
            cap_size.loc[cap_size["cap_size"].isin(allowed), "ticker"]
        )
        return df[df["ticker"].isin(keep)].copy()


# ─────────────────────────────────────────────────────────────────────
# 보조 Filter — Phase 1 완성 작업 단위 2
# ─────────────────────────────────────────────────────────────────────


class TradingValueThresholdParams(ParamsBase):
    avg_period: int = Field(default=5, ge=1, description="직전 N영업일 평균 산출 기간")
    min_value: float = Field(
        default=10_000_000_000,
        gt=0,
        description="평균 거래대금 임계 (원). 예: 1e10 = 100억원",
    )


class TradingValueThresholdFilterNode(FilterNode):
    """직전 N영업일 평균 거래대금(close × volume) ≥ min_value 종목만 통과.

    OHLCV의 별도 거래대금 컬럼이 없어 close × volume으로 근사. 데이터 부족
    종목은 탈락.
    """

    type_name = "trading_value_threshold_filter"
    display_name = "거래대금 임계값"
    Params = TradingValueThresholdParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        today = context.now()
        start = today - timedelta(days=self.params.avg_period * 2 + 14)
        ohlcv = load_bars(context, tickers, bars=self.params.avg_period, daily_start=start)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.avg_period:
                continue
            recent = group.tail(self.params.avg_period)
            trading_value = (recent["close"] * recent["volume"]).mean()
            if trading_value >= self.params.min_value:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


class RSIRangeFilterParams(ParamsBase):
    period: int = Field(default=14, ge=2, description="RSI 계산 기간 (영업일)")
    min: float = Field(default=30.0, ge=0, le=100, description="통과 RSI 하한 (포함)")
    max: float = Field(default=70.0, ge=0, le=100, description="통과 RSI 상한 (포함)")

    @model_validator(mode="after")
    def _validate(self) -> "RSIRangeFilterParams":
        if self.min > self.max:
            raise ValueError(f"RSI min ({self.min}) must be <= max ({self.max})")
        return self


class RSIRangeFilterNode(FilterNode):
    """기준일 RSI(period)가 [min, max] 범위 안에 있는 종목만 통과.

    단순 이동평균 기반 RSI: RS = 평균상승 / 평균하락. 데이터 부족 종목 탈락.
    """

    type_name = "rsi_range_filter"
    display_name = "RSI 범위"
    Params = RSIRangeFilterParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        today = context.now()
        start = today - timedelta(days=self.params.period * 3 + 14)
        ohlcv = load_bars(context, tickers, bars=self.params.period + 1, daily_start=start)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.period + 1:
                continue
            close = group["close"].astype("float64")
            delta = close.diff().dropna()
            recent = delta.tail(self.params.period)
            gain = recent.clip(lower=0).mean()
            loss = (-recent.clip(upper=0)).mean()
            if loss == 0:
                rsi = 100.0
            else:
                rs = gain / loss
                rsi = 100.0 - (100.0 / (1.0 + rs))
            if self.params.min <= rsi <= self.params.max:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


class GoldenCrossFilterParams(ParamsBase):
    short: int = Field(default=5, ge=1, description="단기 이평선 기간 (영업일)")
    long: int = Field(default=20, ge=2, description="장기 이평선 기간 (영업일)")
    within_days: int = Field(
        default=5, ge=1, description="직전 N영업일 이내 상향 돌파(=골든크로스) 발생"
    )

    @model_validator(mode="after")
    def _validate(self) -> "GoldenCrossFilterParams":
        if self.short >= self.long:
            raise ValueError(f"short ({self.short}) must be < long ({self.long})")
        return self


class GoldenCrossFilterNode(FilterNode):
    """단기 MA가 장기 MA를 직전 within_days 영업일 이내 상향 돌파한 종목 통과."""

    type_name = "golden_cross_filter"
    display_name = "골든크로스"
    Params = GoldenCrossFilterParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        today = context.now()
        start = today - timedelta(
            days=(self.params.long + self.params.within_days) * 2 + 14
        )
        ohlcv = load_bars(context, tickers, bars=self.params.long + self.params.within_days + 2, daily_start=start)

        passed: list[str] = []
        min_len = self.params.long + self.params.within_days
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < min_len:
                continue
            close = group["close"].astype("float64").reset_index(drop=True)
            short_ma = close.rolling(self.params.short).mean()
            long_ma = close.rolling(self.params.long).mean()
            diff = short_ma - long_ma
            # 마지막 within_days+1 영업일에 cross(어제 ≤0 → 오늘 >0)가 있었는지.
            # +2를 가져와야 윈도우의 첫 영업일에서 발생한 cross도 잡힌다.
            recent_diff = diff.tail(self.params.within_days + 2).reset_index(drop=True)
            crossed = any(
                pd.notna(recent_diff.iloc[i])
                and pd.notna(recent_diff.iloc[i - 1])
                and recent_diff.iloc[i] > 0
                and recent_diff.iloc[i - 1] <= 0
                for i in range(1, len(recent_diff))
            )
            if crossed:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


BollingerDirection = Literal["upper", "lower"]


class BollingerBreakoutFilterParams(ParamsBase):
    period: int = Field(default=20, ge=2, description="볼린저 밴드 기간 (영업일)")
    std_dev: float = Field(default=2.0, gt=0, description="표준편차 배수")
    direction: BollingerDirection = Field(
        default="upper", description="upper=상단 돌파(close > upper), lower=하단 이탈"
    )


class BollingerBreakoutFilterNode(FilterNode):
    """기준일 종가가 볼린저 밴드를 벗어난 종목만 통과시키는 Filter.

    밴드 = ``period``일 이동평균 ± ``std_dev``×표준편차. ``direction="upper"``면
    상단 돌파(과열·강세), ``"lower"``면 하단 이탈(과매도) 종목을 발굴한다.
    """

    type_name = "bollinger_breakout_filter"
    display_name = "볼린저 밴드 돌파"
    Params = BollingerBreakoutFilterParams
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        today = context.now()
        start = today - timedelta(days=self.params.period * 2 + 14)
        ohlcv = load_bars(context, tickers, bars=self.params.period, daily_start=start)

        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.period:
                continue
            close = group["close"].astype("float64")
            window = close.tail(self.params.period)
            ma = window.mean()
            sd = window.std(ddof=0)
            last_close = float(close.iloc[-1])
            if self.params.direction == "upper":
                if last_close > ma + self.params.std_dev * sd:
                    passed.append(ticker)
            else:
                if last_close < ma - self.params.std_dev * sd:
                    passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


class ListedPeriodFilterParams(ParamsBase):
    min_days_since_ipo: int = Field(
        default=365,
        ge=0,
        description="상장 후 경과 영업일이 아닌 달력일 기준 최소 일수 (포함).",
    )


class ListedPeriodFilterNode(FilterNode):
    """기준일 기준 상장 경과일이 ``min_days_since_ipo`` 이상인 종목만 통과.

    상장일은 ``DataSource.get_listing_dates``(.mst 종목 마스터 내장 필드)에서
    조회 — KIS HTTP 호출 0회. 상장일을 알 수 없는 ticker(마스터에 없거나
    파싱 불가)는 보수적으로 탈락 — "신규 상장 제외" 의도상 검증 불가 종목을
    통과시키지 않는다.
    """

    type_name = "listed_period_filter"
    display_name = "상장기간"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ListedPeriodFilterParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        today = context.now()
        listing = context.data_source.get_listing_dates(tickers)
        listed_on = dict(zip(listing["ticker"], listing["listing_date"]))

        passed = [
            t
            for t in tickers
            if t in listed_on
            and (today - listed_on[t]).days >= self.params.min_days_since_ipo
        ]
        return df[df["ticker"].isin(passed)].copy()
