"""분봉 순수 로직 — KIS 라벨→ts 매핑, 세션 상수, 리샘플 (ADR 0014 전반부).

## 봉의 정체성 = bar_close

``ts``는 봉 **종료** 시각(naive KST). "봉이 보인다 ⇔ ts ≤ cutoff"가 look-ahead
의 유일한 술어다 — 봉 시작/종료 모호성이 남으면 한 봉짜리 미래참조가 잔존한다
(설계문서 2026-08-25 §2-2).

## KIS 분봉 라벨 실측 (2026-08-25, FHKST03010230, 005930·20260821)

- 하루 첫 라벨 = ``090000`` → **라벨은 봉 시작 분**이다 (09:00:00~09:00:59 체결).
- ``151900`` 다음 라벨이 곧바로 ``153000`` — 15:20~15:29 봉은 존재하지 않고
  ``153000`` 라벨 하나가 **종가 동시호가**(15:20~15:30 단일가) 체결 전체를
  담는다(직전 봉의 ~30배 거래량).

따라서 매핑은: 일반 라벨 HHMM00 → ts = 라벨+1분, ``153000`` → ts = 15:30.
이 매핑 덕에 15m 리샘플에서 동시호가는 마지막 버킷 (15:15, 15:30]에 **자연
병합**된다 — 별도 병합 규칙이 아니라 ts 정의의 귀결.

## 시간대 규약

새 분봉 경로의 datetime은 전부 **naive KST**다 — 기존 코드가 date를 KST
암묵으로 다루는 규약의 연장. tz-aware 입력은 경계(settle)에서 KST로 변환 후
naive화한다.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from .errors import DataSourceError

#: 분봉 경로의 표준 컬럼 — DataSource.get_intraday_ohlcv 계약.
INTRADAY_COLUMNS = ["ticker", "ts", "open", "high", "low", "close", "volume"]

#: 리샘플 가능한 봉 단위와 분 수. "1m"은 원본 passthrough.
INTRADAY_TIMEFRAMES: dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "60m": 60,
}

#: KRX 정규장 세션 (naive KST time).
SESSION_OPEN = time(9, 0)
SESSION_CLOSE = time(15, 30)
#: 종가 동시호가 라벨 — 이 라벨만 "라벨+1분" 규칙의 예외 (ts = 15:30).
CLOSING_AUCTION_LABEL = "153000"


class IntradayHistoryLimitError(DataSourceError):
    """KIS 일별분봉의 서버 보관 한도(약 1년)를 넘는 과거 요청.

    조용히 절단해 돌려주면 백테스트가 "데이터가 그만큼뿐"인 것과 "서버가 안
    주는 것"을 구분 못 한다 — 명시 거부가 백테스트 정직성이다.
    """


def label_to_ts(day: date, label: str) -> datetime:
    """KIS 분봉 라벨(HHMMSS, 봉 시작 분) → ts(봉 종료, naive KST).

    실측 근거는 모듈 docstring. 종가 동시호가 라벨(153000)만 ts=15:30.
    """
    if label == CLOSING_AUCTION_LABEL:
        return datetime.combine(day, SESSION_CLOSE)
    start = datetime.combine(
        day, time(int(label[0:2]), int(label[2:4]), int(label[4:6]))
    )
    return start + timedelta(minutes=1)


def _bucket_ends(ts: pd.Series, minutes: int) -> pd.Series:
    """09:00 앵커 격자에서 각 ts가 속한 버킷의 종료 시각.

    버킷 = (end - minutes, end]. 세션 마감(15:30)을 넘는 격자 끝은 15:30으로
    clamp — 60m 격자의 마지막 버킷 (15:00, 16:00]이 가짜 시각 16:00을 달지
    않게 (실제 봉 종료는 15:30이므로 그것이 정직한 ts다).
    """
    day = ts.dt.normalize()
    anchor = day + pd.Timedelta(hours=SESSION_OPEN.hour, minutes=SESSION_OPEN.minute)
    elapsed_min = (ts - anchor).dt.total_seconds() / 60.0
    import numpy as np

    buckets = np.ceil(elapsed_min / minutes) * minutes
    ends = anchor + pd.to_timedelta(buckets, unit="m")
    session_close = day + pd.Timedelta(
        hours=SESSION_CLOSE.hour, minutes=SESSION_CLOSE.minute
    )
    return ends.where(ends <= session_close, session_close)


def resample_intraday(df_1m: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """1분봉 long form → 요청 봉 단위. 빈 버킷은 행 없음(결측 봉 무합성).

    결측(VI·단축 세션)에 forward-fill로 가격을 지어내지 않는다 — 갭은 갭으로
    남는 것이 정직하다. 집계: open=버킷 첫 봉, high/low=극값, close=마지막 봉,
    volume=합.
    """
    if timeframe not in INTRADAY_TIMEFRAMES:
        raise ValueError(
            f"지원하지 않는 분봉 단위 {timeframe!r} — "
            f"{sorted(INTRADAY_TIMEFRAMES)} 중 하나여야 한다"
        )
    if len(df_1m) == 0:
        return pd.DataFrame(columns=INTRADAY_COLUMNS)
    df = df_1m.sort_values(["ticker", "ts"]).reset_index(drop=True)
    if timeframe == "1m":
        return df[INTRADAY_COLUMNS]
    df = df.assign(
        _bucket=_bucket_ends(pd.to_datetime(df["ts"]), INTRADAY_TIMEFRAMES[timeframe])
    )
    agg = (
        df.groupby(["ticker", "_bucket"], sort=True)
        .agg(
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            volume=("volume", "sum"),
        )
        .reset_index()
        .rename(columns={"_bucket": "ts"})
        .sort_values(["ts", "ticker"])
        .reset_index(drop=True)
    )
    return agg[INTRADAY_COLUMNS]
