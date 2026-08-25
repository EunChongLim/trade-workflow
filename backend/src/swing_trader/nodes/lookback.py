"""load_bars — 노드 lookback 데이터의 timeframe 분기 단일 지점 (ADR 0014 S4).

가격-generic 노드(data_timeframe="execution")는 데이터를 이 함수로 받는다:

- **D 경로 = 기존 호출 바이트 동일.** 노드가 스스로 계산하던 달력일 패딩
  창(``daily_start``)을 그대로 ``get_ohlcv(tickers, daily_start, now())``에
  넘긴다 — 창 폭이 1일이라도 달라지면 EMA류 지표가 흔들려 골든(사전/사후 비트
  동일)이 깨진다. 그래서 D의 창 계산은 헬퍼로 흡수하지 않고 노드에 남긴다.
- **intraday 경로**: ``reference_ts``(기준 봉 종료 시각)까지의 완결 봉을
  스펙 timeframe으로 가져와 ``ts``→``date``로 개명한다 — 노드의
  ``sort_values("date")``·``iloc[-N:]``(봉 수) 계산이 두 경로에서 동일하게
  성립한다. 창은 필요한 봉 수를 세션 수로 환산한 뒤 일봉 idiom과 같은
  달력일 패딩(×2+14)을 적용 — 휴장·결측에 보수적.

look-ahead: 두 경로 모두 CutoffDataSource를 그대로 통과하므로(같은 ds) 봉
가시성은 하네스가 보장한다 — 이 함수는 창을 *넉넉히* 잡을 뿐 미래를 자르는
책임이 없다.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import pandas as pd

from ..data_sources.intraday import INTRADAY_TIMEFRAMES, SESSION_OPEN
from .base import ExecutionContext
from .bars import bar_close_times


def load_bars(
    context: ExecutionContext,
    tickers: list[str],
    *,
    bars: int,
    daily_start: date,
) -> pd.DataFrame:
    """노드 lookback OHLCV — 컬럼 [ticker, date, open, high, low, close, volume].

    ``bars``: 노드 계산에 필요한 완결 봉 수(현재 봉 포함). ``daily_start``:
    D 경로에서 쓸, 노드가 기존 idiom으로 계산한 시작 달력일(비트 동일 보존).
    """
    ds = context.data_source
    if context.timeframe == "D":
        return ds.get_ohlcv(tickers, daily_start, context.now())
    if context.timeframe not in INTRADAY_TIMEFRAMES:
        raise ValueError(f"알 수 없는 timeframe {context.timeframe!r}")
    if context.reference_ts is None:
        raise ValueError(
            "intraday 실행인데 reference_ts가 없다 — 엔진/실행기가 기준 봉 "
            "종료 시각을 주입해야 한다 (ADR 0014 S4)"
        )
    bars_per_session = len(bar_close_times(context.timeframe))
    sessions = math.ceil(bars / bars_per_session)
    start = datetime.combine(
        context.reference_ts.date() - timedelta(days=sessions * 2 + 14),
        time(SESSION_OPEN.hour, SESSION_OPEN.minute),
    )
    out = ds.get_intraday_ohlcv(
        tickers, start, context.reference_ts, context.timeframe
    )
    return out.rename(columns={"ts": "date"})
