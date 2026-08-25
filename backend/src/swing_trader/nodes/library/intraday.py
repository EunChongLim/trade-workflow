"""intraday 전용 Filter 노드 — 분봉 데이터로만 성립하는 어휘 (ADR 0014 S4).

셋 다 ``data_timeframe="execution"``(실행 봉을 읽음 — 타점 포트 자격의 근거)
이고 ``supported_timeframes``에서 **D를 뺀다** — 일봉 그래프에 들어가면 규칙
2가 거부한다. 봉 수 파라미터는 ``*_bars`` 명명 — 일봉 노드의 period(영업일)와
이름 층위에서 구분해 "20봉선을 20일선으로 오독"을 막는다.

관심종목 한정: 전시장 소스 하류에 이 노드들이 오면 규칙 4
(full_market_intraday)가 스펙 검증에서 거부한다 — KIS 분봉 콜 볼륨의 물리
제약이 어휘 수준에서 강제된다.
"""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, FilterNode, ParamsBase
from ..lookback import load_bars

#: intraday 전용 — 일봉 제외.
INTRADAY_ONLY = frozenset(ALL_TIMEFRAMES - {"D"})


def _require_intraday(context: ExecutionContext, type_name: str) -> None:
    """intraday 실행 컨텍스트 강제 — 일봉 컨텍스트의 조용한 오판 차단.

    Pipeline 검증(규칙 2)이 일봉 스펙을 먼저 거부하지만, 노드 직접 실행 경로도
    같은 문으로 막는다 (엔진의 SUPPORTED 가드와 동일한 이중 방어).
    """
    if context.timeframe == "D" or context.reference_ts is None:
        raise RuntimeError(
            f"{type_name}은 intraday 전용이다 — timeframe이 분봉이고 "
            "reference_ts(기준 봉 종료 시각)가 주입된 실행에서만 동작한다 "
            "(ADR 0014 S4)"
        )


def _session_bars_of(ohlcv: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
    """당일 세션의 완결 봉만 — reference_ts 날짜 기준 (세션 격리)."""
    dates = pd.to_datetime(ohlcv["date"])
    return ohlcv[dates.dt.date == context.reference_ts.date()]


class IntradayVolumeSurgeFilterParams(ParamsBase):
    lookback_bars: int = Field(
        default=20, ge=2, description="직전 N봉 평균 거래량 산출 봉 수"
    )
    multiplier: float = Field(
        default=3.0, gt=1, description="현재 봉 거래량이 평균의 X배 이상이면 통과"
    )


class IntradayVolumeSurgeFilterNode(FilterNode):
    """현재 봉 거래량이 직전 ``lookback_bars``봉 평균의 X배 이상인 종목 통과.

    일봉 ``volume_surge_filter``의 봉 단위 대응물 — 장중 수급 쏠림의 관측면.
    직전 평균이 0이거나 봉 수 부족이면 탈락(보수적).
    """

    type_name = "intraday_volume_surge_filter"
    display_name = "분봉 거래량 급증"
    Params = IntradayVolumeSurgeFilterParams
    supported_timeframes = INTRADAY_ONLY
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        _require_intraday(context, self.type_name)
        n = self.params.lookback_bars
        ohlcv = load_bars(context, tickers, bars=n + 1, daily_start=context.now())
        passed: list[str] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker].sort_values("date")
            if len(group) < n + 1:
                continue
            last_volume = float(group.iloc[-1]["volume"])
            prior_avg = float(group.iloc[-(n + 1) : -1]["volume"].mean())
            if prior_avg <= 0:
                continue
            if last_volume >= prior_avg * self.params.multiplier:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


class VWAPPullbackFilterParams(ParamsBase):
    band_pct: float = Field(
        default=1.0, ge=0.0, description="VWAP 대비 허용 괴리 (%, ± 양방향)"
    )
    min_bars: int = Field(
        default=3, ge=1, description="판정 최소 당일 완결 봉 수 (초반 노이즈 컷)"
    )


class VWAPPullbackFilterNode(FilterNode):
    """현재 봉 종가가 당일 누적 VWAP의 ±band% 이내면 통과 (VWAP 눌림 회귀).

    VWAP = Σ(완결 봉 close×volume) ÷ Σ(volume) — **당일 세션 완결 봉 누적만**
    (진행 중 봉 불포함 = stateless·look-ahead 0). 당일 봉이 ``min_bars`` 미만
    이면 탈락.
    """

    type_name = "vwap_pullback_filter"
    display_name = "VWAP 눌림"
    Params = VWAPPullbackFilterParams
    supported_timeframes = INTRADAY_ONLY
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        _require_intraday(context, self.type_name)
        # 당일 세션 전 봉이면 충분 — bars_per_session 상한으로 넉넉히.
        ohlcv = load_bars(context, tickers, bars=1, daily_start=context.now())
        session = _session_bars_of(ohlcv, context)
        band = self.params.band_pct / 100.0
        passed: list[str] = []
        for ticker in tickers:
            group = session[session["ticker"] == ticker].sort_values("date")
            if len(group) < self.params.min_bars:
                continue
            vol_sum = float(group["volume"].sum())
            if vol_sum <= 0:
                continue
            vwap = float((group["close"] * group["volume"]).sum()) / vol_sum
            last_close = float(group.iloc[-1]["close"])
            if vwap <= 0:
                continue
            if abs(last_close - vwap) / vwap <= band:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()


class OpeningRangeBreakoutFilterParams(ParamsBase):
    opening_bars: int = Field(
        default=2, ge=1, description="시가 레인지를 이루는 당일 첫 봉 수"
    )


class OpeningRangeBreakoutFilterNode(FilterNode):
    """현재 봉 종가가 당일 첫 ``opening_bars``봉 최고가를 돌파하면 통과 (ORB).

    레인지 형성 전(당일 완결 봉 ≤ opening_bars)이면 판정 불가 = 탈락.
    """

    type_name = "opening_range_breakout_filter"
    display_name = "시가 레인지 돌파"
    Params = OpeningRangeBreakoutFilterParams
    supported_timeframes = INTRADAY_ONLY
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        tickers = df["ticker"].tolist()
        if not tickers:
            return df.iloc[0:0].copy()
        _require_intraday(context, self.type_name)
        ohlcv = load_bars(context, tickers, bars=1, daily_start=context.now())
        session = _session_bars_of(ohlcv, context)
        n = self.params.opening_bars
        passed: list[str] = []
        for ticker in tickers:
            group = session[session["ticker"] == ticker].sort_values("date")
            if len(group) <= n:
                continue  # 레인지 형성 전
            or_high = float(group.iloc[:n]["high"].max())
            last_close = float(group.iloc[-1]["close"])
            if last_close > or_high:
                passed.append(ticker)
        return df[df["ticker"].isin(passed)].copy()
