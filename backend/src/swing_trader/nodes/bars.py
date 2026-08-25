"""엔진 봉 격자 — 시간 원자 BarKey와 세션 격자 (ADR 0014 후반부, S3b).

## BarKey = (day, seq)

시뮬 엔진의 시간 원자. 일봉은 하루 1봉(seq=0), 분봉은 세션 격자 순번. 전순서
튜플이라 기존 당일 청산 금지 가드 ``d <= pos.entry_date``가 ``bar <=
pos.entry_bar``로 치환되면 — 일봉에선 정확히 동치(하위호환), 분봉에선 "같은
봉 진입·청산 금지 + 다음 봉부터 청산 가능" = 하루 수회 왕복이 자연 성립한다.

격자는 봉 **종료** 시각(bar_close) 기준 — 데이터 계층 ts 정의
(``data_sources/intraday.py``)와 같은 자다. 일봉의 ts는 세션 마감(15:30)으로
정의해 분봉 축과 비교 가능하게 한다.

격자는 *가능한* 봉의 자리다 — 실제 데이터가 없는 자리(결측·VI·1m의
15:21~15:29 무체결대)는 실행 시 그 스텝에서 봉을 못 찾을 뿐이며, 없는 봉을
합성하지 않는다(ADR 0014 결측 정책).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from ..data_sources.intraday import (
    INTRADAY_TIMEFRAMES,
    SESSION_CLOSE,
    SESSION_OPEN,
)


class BarKey(NamedTuple):
    day: date
    seq: int


def bar_close_times(timeframe: str) -> list[time]:
    """timeframe의 하루 세션 격자 — 봉 종료 시각 오름차순.

    "D"는 [15:30] 하나. 분봉은 09:00 앵커에서 timeframe 간격, 세션 마감을
    넘는 격자 끝은 15:30으로 clamp (리샘플 ``_bucket_ends``와 동일 규칙 —
    60m의 마지막 봉 (15:00, 15:30]).
    """
    if timeframe == "D":
        return [SESSION_CLOSE]
    if timeframe not in INTRADAY_TIMEFRAMES:
        raise ValueError(
            f"지원하지 않는 timeframe {timeframe!r} — "
            f"'D' 또는 {sorted(INTRADAY_TIMEFRAMES)} 중 하나여야 한다"
        )
    step = timedelta(minutes=INTRADAY_TIMEFRAMES[timeframe])
    anchor = datetime(2000, 1, 1, SESSION_OPEN.hour, SESSION_OPEN.minute)
    close = datetime(2000, 1, 1, SESSION_CLOSE.hour, SESSION_CLOSE.minute)
    out: list[time] = []
    cur = anchor + step
    while cur < close:
        out.append(cur.time())
        cur += step
    out.append(SESSION_CLOSE)
    return out


def session_bars(business_days: list[date], timeframe: str) -> list[BarKey]:
    """영업일 캘린더 × timeframe 격자 → 시뮬이 걷는 BarKey 시퀀스 (오름차순)."""
    n = len(bar_close_times(timeframe))
    return [BarKey(d, seq) for d in business_days for seq in range(n)]


def bar_ts(bar: BarKey, timeframe: str) -> datetime:
    """BarKey → 봉 종료 시각(naive KST). 데이터 계층 ts와 같은 축."""
    return datetime.combine(bar.day, bar_close_times(timeframe)[bar.seq])
