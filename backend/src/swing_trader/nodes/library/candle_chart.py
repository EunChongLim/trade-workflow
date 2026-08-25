"""CandleChart Output 노드 — 입력 ticker별 OHLCV + 이평선을 nested 컬럼으로 추가.

프론트의 lightweight-charts가 row.ohlcv를 그대로 캔들 시리즈로 사용. 입력의 거래
컬럼(entry_date / exit_date / entry_price / exit_price)은 그대로 보존되어 프론트에서
마커로 자동 매핑된다.
"""

from __future__ import annotations

import math
from datetime import date

import pandas as pd
from pydantic import Field, field_validator

from ..base import ALL_TIMEFRAMES, ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError
from ..progress import raise_if_cancelled


class CandleChartParams(ParamsBase):
    period_days: int = Field(
        default=120,
        ge=1,
        description="기준 시점 직전 N영업일의 OHLCV를 차트에 표시.",
    )
    # ``default_factory``가 아니라 ``default``인 이유 (감사 F-8): pydantic v2는
    # JSON Schema에 default_factory의 결과를 싣지 않는다. 그래서 프론트
    # 파라미터 패널이 이 칸을 **빈 값**으로 그렸고, 설명은 "빈 리스트면 이평선
    # 없음"이라 말하는데 실행하면 MA_5/20/60이 그려졌다 — 화면과 실제가 갈렸다.
    # 리터럴 default는 스키마에 실려(`"default": [5, 20, 60]`) 새 노드가 그 값으로
    # 시드되고, 사용자가 칸을 비우면 그때는 진짜 빈 리스트가 된다.
    # (pydantic v2는 가변 default를 인스턴스마다 복사하므로 공유 사고는 없다.)
    ma_periods: list[int] = Field(
        default=[5, 20, 60],
        description="이평선 기간 리스트. 빈 리스트면 이평선 없음.",
    )

    @field_validator("ma_periods")
    @classmethod
    def _validate_ma_periods(cls, v: list[int]) -> list[int]:
        for n in v:
            if n < 1:
                raise ValueError(f"ma_periods must be positive, got {n}")
        return v


class CandleChartOutputNode(OutputNode):
    """입력 종목들의 OHLCV 캔들 + 이동평균을 차트로 보여주는 Output.

    각 ticker에 기준일 직전 ``period_days``일 캔들과 ``ma_periods`` 이평선을
    부착한다. 입력에 거래 컬럼(entry_date/exit_date 등)이 있으면 매수·청산
    마커로 자동 표시 — Backtest 결과 시각화에 사용. 입력은 passthrough.
    """

    type_name = "candle_chart"
    display_name = "캔들 차트"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = CandleChartParams

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # 외부 효과 없음 — run에서 데이터 enrichment 처리
        pass

    def run(
        self, inputs: list[pd.DataFrame], context: ExecutionContext
    ) -> pd.DataFrame:
        # 베이스 검증(1개 입력, ticker 컬럼) + passthrough
        df_in = super().run(inputs, context)
        if len(df_in) == 0:
            out = df_in.copy()
            out["ohlcv"] = []
            return out

        ds = context.data_source
        if ds is None:
            raise NodeContractError(
                type_name=self.type_name,
                message="CandleChart requires ExecutionContext.data_source",
            )

        params: CandleChartParams = self.params  # type: ignore[assignment]
        ref = context.now()
        # 기준일 직전 period_days 영업일을 가져오기 위해 충분한 캘린더 윈도우 확보.
        # 이평선 계산을 위해 max(ma_periods)만큼 추가 prefetch.
        ma_max = max(params.ma_periods, default=0)
        # 영업일 기준 period_days + ma_max를 커버하려면 달력일 기준 ~1.7배 buffer
        fetch_calendar_days = int((params.period_days + ma_max) * 2 + 30)
        fetch_start = pd.Timestamp(ref) - pd.Timedelta(days=fetch_calendar_days)
        all_business_days = ds.get_business_days(fetch_start.date(), ref)
        if not all_business_days:
            out = df_in.copy()
            out["ohlcv"] = [[] for _ in range(len(out))]
            return out

        window = all_business_days[-(params.period_days + ma_max) :]
        display_window = all_business_days[-params.period_days :]
        display_start = display_window[0]
        fetch_actual_start = window[0]

        tickers = df_in["ticker"].tolist()
        # ticker 1개씩 fetch — 매번 cancel 체크 가능. CachedDataSource가 인스턴스 단위로
        # 캐시 hit을 보장하므로 묶음 호출 대비 추가 비용은 거의 없음.
        series_by_ticker: dict[str, list[dict]] = {}
        for ticker in tickers:
            raise_if_cancelled(where=f"candle_chart ticker={ticker}")
            ohlcv = ds.get_ohlcv([ticker], fetch_actual_start, ref)
            if len(ohlcv) > 0:
                ohlcv = ohlcv.copy()
                ohlcv["date"] = pd.to_datetime(ohlcv["date"])
            series_by_ticker[ticker] = _build_series(
                ohlcv, ticker, display_start, params.ma_periods
            )

        out = df_in.copy()
        out["ohlcv"] = out["ticker"].map(series_by_ticker)
        return out


def _build_series(
    ohlcv: pd.DataFrame,
    ticker: str,
    display_start: date,
    ma_periods: list[int],
) -> list[dict]:
    if len(ohlcv) == 0:
        return []
    df = ohlcv[ohlcv["ticker"] == ticker].sort_values("date").reset_index(drop=True)
    if len(df) == 0:
        return []
    for n in ma_periods:
        df[f"ma_{n}"] = df["close"].rolling(window=n, min_periods=n).mean()

    df = df[df["date"] >= pd.Timestamp(display_start)]
    rows: list[dict] = []
    for record in df.to_dict(orient="records"):
        row = {
            "date": record["date"].date().isoformat(),
            "open": float(record["open"]),
            "high": float(record["high"]),
            "low": float(record["low"]),
            "close": float(record["close"]),
            "volume": int(record["volume"]),
        }
        for n in ma_periods:
            val = record.get(f"ma_{n}")
            row[f"ma_{n}"] = (
                None
                if val is None or (isinstance(val, float) and math.isnan(val))
                else float(val)
            )
        rows.append(row)
    return rows
