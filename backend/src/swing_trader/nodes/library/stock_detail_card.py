"""StockDetailCard Output 노드 — 입력 ticker별 분석 메트릭을 nested ``card`` 컬럼으로.

CandleChart과 동일 패턴: 다중 ticker 입력을 passthrough하고 행별 ``card`` dict를
부착한다. ``card``는 metric 묶음별 하위 dict — price / fundamental / indicators는
기본, demand(외국인·기관)는 KRX 회원 인증이 필요해 ``metrics``에 명시 선택 시에만.
프론트는 ``card`` 컬럼을 감지해 종목 셀렉터 + 묶음별 카드 섹션으로 렌더.
"""

from __future__ import annotations

import math

import pandas as pd
from pydantic import Field, field_validator

from ..base import ALL_TIMEFRAMES, ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError
from ..progress import raise_if_cancelled

_ALLOWED_GROUPS = ("price", "fundamental", "indicators", "demand")
# 52주 ≈ 252 영업일. high/low 윈도우.
_WEEK52_BDAYS = 252


def _f(v: object) -> float | None:
    if v is None:
        return None
    fv = float(v)  # type: ignore[arg-type]
    return None if math.isnan(fv) else fv


class StockDetailCardParams(ParamsBase):
    # 리터럴 default — default_factory는 JSON Schema에 실리지 않아 프론트가
    # 기본값을 못 보여 준다 (감사 F-8, candle_chart.ma_periods와 같은 사유).
    metrics: list[str] = Field(
        default=["price", "fundamental", "indicators"],
        description=(
            "카드에 포함할 메트릭 묶음. price/fundamental/indicators/demand. "
            "demand(외국인·기관)는 KRX 회원 인증 필요 — 명시 선택 시에만."
        ),
    )

    rsi_period: int = Field(
        default=14, ge=2, description="indicators 묶음 RSI 계산 기간 (영업일)."
    )
    ma_periods: list[int] = Field(
        default=[5, 20, 60],
        description="indicators 묶음 이동평균 기간 리스트.",
    )
    demand_period_days: int = Field(
        default=20,
        ge=1,
        description="demand 묶음 외국인·기관 순매수 누적 영업일 수.",
    )

    @field_validator("metrics")
    @classmethod
    def _validate_metrics(cls, v: list[str]) -> list[str]:
        unknown = [g for g in v if g not in _ALLOWED_GROUPS]
        if unknown:
            raise ValueError(
                f"unknown metric group(s): {unknown}; allowed={list(_ALLOWED_GROUPS)}"
            )
        if not v:
            raise ValueError("metrics must not be empty")
        return v

    @field_validator("ma_periods")
    @classmethod
    def _validate_ma_periods(cls, v: list[int]) -> list[int]:
        for n in v:
            if n < 1:
                raise ValueError(f"ma_periods must be positive, got {n}")
        return v


class StockDetailCardOutputNode(OutputNode):
    """발굴된 종목별 분석 메트릭을 묶음 카드로 보여주는 Output.

    각 ticker에 ``metrics`` 묶음을 부착한다 — price(현재가/등락률/52주H·L),
    fundamental(시총/거래량), indicators(RSI/이평), demand(외국인·기관 누적).
    demand는 KRX 회원 인증이 필요해 ``metrics``에 명시 선택 시에만 계산한다.
    프론트는 종목 셀렉터 + 묶음별 섹션으로 렌더. 입력은 passthrough.
    """

    type_name = "stock_detail_card"
    display_name = "종목 상세 카드"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = StockDetailCardParams

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # 외부 효과 없음 — run에서 데이터 enrichment 처리
        pass

    def run(
        self, inputs: list[pd.DataFrame], context: ExecutionContext
    ) -> pd.DataFrame:
        df_in = super().run(inputs, context)
        if len(df_in) == 0:
            out = df_in.copy()
            out["card"] = []
            return out

        ds = context.data_source
        if ds is None:
            raise NodeContractError(
                type_name=self.type_name,
                message="StockDetailCard requires ExecutionContext.data_source",
            )

        params: StockDetailCardParams = self.params  # type: ignore[assignment]
        ref = context.now()
        groups = params.metrics

        fetch_calendar_days = int(_WEEK52_BDAYS * 2 + 30)
        fetch_start = (pd.Timestamp(ref) - pd.Timedelta(days=fetch_calendar_days)).date()
        bdays = ds.get_business_days(fetch_start, ref)
        ohlcv_start = bdays[0] if bdays else fetch_start

        tickers = df_in["ticker"].tolist()

        market_cap_by_ticker: dict[str, object] = {}
        if "fundamental" in groups:
            mcap = ds.get_market_cap(tickers, reference_date=ref)
            market_cap_by_ticker = dict(
                zip(mcap["ticker"], mcap["market_cap"])
            )

        want_demand = "demand" in groups
        if want_demand and bdays:
            demand_start = (
                bdays[-params.demand_period_days]
                if len(bdays) >= params.demand_period_days
                else bdays[0]
            )
        else:
            demand_start = ohlcv_start

        card_by_ticker: dict[str, dict] = {}
        for ticker in tickers:
            raise_if_cancelled(where=f"stock_detail_card ticker={ticker}")
            series = ds.get_ohlcv([ticker], ohlcv_start, ref)
            if len(series) > 0:
                series = series.copy()
                series["date"] = pd.to_datetime(series["date"])
                series = series[series["ticker"] == ticker].sort_values("date")
            card: dict[str, dict] = {}
            if "price" in groups:
                card["price"] = _price_group(series)
            if "fundamental" in groups:
                card["fundamental"] = _fundamental_group(
                    series, market_cap_by_ticker.get(ticker)
                )
            if "indicators" in groups:
                card["indicators"] = _indicators_group(
                    series, params.rsi_period, params.ma_periods
                )
            if want_demand:
                inv = ds.get_investor_net_buy([ticker], demand_start, ref)
                card["demand"] = _demand_group(inv)
            card_by_ticker[ticker] = card

        out = df_in.copy()
        out["card"] = out["ticker"].map(card_by_ticker)
        return out


def _price_group(series: pd.DataFrame) -> dict:
    if len(series) == 0:
        return {
            "price": None,
            "change_pct": None,
            "week52_high": None,
            "week52_low": None,
        }
    close = series["close"].astype("float64")
    last = float(close.iloc[-1])
    prev = float(close.iloc[-2]) if len(close) >= 2 else None
    change_pct = (
        None if prev is None or prev == 0 else (last - prev) / prev * 100.0
    )
    window = series.tail(_WEEK52_BDAYS)
    return {
        "price": _f(last),
        "change_pct": _f(change_pct),
        "week52_high": _f(window["high"].astype("float64").max()),
        "week52_low": _f(window["low"].astype("float64").min()),
    }


def _fundamental_group(series: pd.DataFrame, market_cap: object) -> dict:
    volume = (
        int(series["volume"].iloc[-1]) if len(series) > 0 else None
    )
    return {
        "market_cap": None if market_cap is None else int(market_cap),  # type: ignore[arg-type]
        "volume": volume,
    }


def _indicators_group(
    series: pd.DataFrame, rsi_period: int, ma_periods: list[int]
) -> dict:
    out: dict = {"rsi": None}
    if len(series) == 0:
        for n in ma_periods:
            out[f"ma_{n}"] = None
        return out
    close = series["close"].astype("float64")
    if len(close) >= rsi_period + 1:
        delta = close.diff().dropna()
        recent = delta.tail(rsi_period)
        gain = recent.clip(lower=0).mean()
        loss = (-recent.clip(upper=0)).mean()
        out["rsi"] = 100.0 if loss == 0 else 100.0 - (100.0 / (1.0 + gain / loss))
    for n in ma_periods:
        ma = close.rolling(window=n, min_periods=n).mean()
        out[f"ma_{n}"] = _f(ma.iloc[-1])
    return out


def _demand_group(investor: pd.DataFrame) -> dict:
    if len(investor) == 0:
        return {"foreign_net_buy": 0, "institution_net_buy": 0}
    return {
        "foreign_net_buy": int(investor["foreign_net_buy"].sum()),
        "institution_net_buy": int(investor["institution_net_buy"].sum()),
    }
