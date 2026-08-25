"""``cutoff_date`` 이후 데이터를 base에 노출하지 않는 데코레이터 DataSource.

필터 노드 look-ahead 부재 회귀 검증의 인프라
(.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md).
같은 reference_time ``t``에서 (1) 전체 base, (2) ``CutoffDataSource(base, t)``로
두 번 실행해 결과가 동일하면 그 노드·그 시점에 미래 데이터를 본 흔적이 없다.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from .base import DataSource
from .intraday import INTRADAY_COLUMNS, SESSION_CLOSE

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]
# 지수는 단일 계열이라 ``ticker`` 컬럼이 없다 (DataSource.get_index_ohlcv 계약).
_INDEX_OHLCV_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class CutoffDataSource(DataSource):
    """``base`` DataSource를 감싸고 ``cutoff_date`` 초과 데이터를 차단.

    ## 분봉 2중 clip (ADR 0014 §2-2)

    ``cutoff_ts``(naive KST)를 주면 시점이 **장중**이 된다:

    1. 분봉 — ``ts ≤ cutoff_ts``만 노출 (부분봉·진행중 봉 절대 비노출).
    2. **일봉을 포함한 전 date 메서드** — cutoff_ts가 장마감(15:30) 전이면
       당일 일봉은 아직 존재하지 않는 데이터이므로 전일까지만 노출한다.
       15m 백테스트의 10:30 시점에 시황 게이트류 일봉 노드가 당일 종가를
       읽는 미래참조가 이 규칙 없이는 하네스로 잡히지 않는다.

    ``cutoff_ts`` 없는 기존(일봉 하네스) 경로는 동작 불변 — 컷오프가 항상
    일 단위(장마감 후 의미)라 당일 일봉 가시가 정확하다.
    """

    def __init__(
        self,
        base: DataSource,
        cutoff_date: date,
        *,
        cutoff_ts: datetime | None = None,
    ):
        if cutoff_ts is not None and cutoff_ts.date() != cutoff_date:
            raise ValueError(
                f"cutoff_ts({cutoff_ts})의 날짜와 cutoff_date({cutoff_date})가 "
                "다릅니다 — 같은 시점을 가리켜야 한다"
            )
        self._base = base
        self._cutoff_ts = cutoff_ts
        # 일봉 시야의 실효 경계: 장중이면 당일 봉이 아직 없다.
        if cutoff_ts is not None and cutoff_ts.time() < SESSION_CLOSE:
            self._cutoff_date = cutoff_date - timedelta(days=1)
        else:
            self._cutoff_date = cutoff_date
        # 분봉 시야의 경계: 명시 시각, 없으면 그날 전체 (일봉 하네스 하위호환).
        self._intraday_boundary = (
            cutoff_ts
            if cutoff_ts is not None
            else datetime.combine(cutoff_date, time(23, 59, 59))
        )

    def get_intraday_ohlcv(
        self,
        tickers: list[str],
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        clipped_end = min(end, self._intraday_boundary)
        if start > clipped_end:
            return pd.DataFrame(columns=INTRADAY_COLUMNS)
        return self._base.get_intraday_ohlcv(tickers, start, clipped_end, timeframe)

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)
        return self._base.get_ohlcv(tickers, start, clipped_end)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        return self._base.get_investor_net_buy(tickers, start, clipped_end)

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        """지수/업종지수 OHLCV — ``get_ohlcv``와 **같은 clip 규약**.

        이걸 감싸지 않으면 베이스의 ``NotImplementedError``가 그대로 올라와,
        지수에 기대는 노드(``market_trend_filter``·``sector_trend_filter``·
        ``sector_momentum_filter``·``relative_strength_score``·
        ``regime_weight_score``)는 look-ahead 회귀 하네스로 *잴 수조차* 없었다.
        하필 시황 게이트 계열이라 못 재는 자리가 가장 아픈 자리였다.
        """
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return pd.DataFrame(columns=_INDEX_OHLCV_COLUMNS)
        return self._base.get_index_ohlcv(index_code, start, clipped_end)

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_ticker_names(tickers)

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_market_cap_size(tickers)

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_industry(tickers)

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listed_shares(tickers)

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        return self._base.get_listing_dates(tickers)

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return self._base.get_all_tickers(include_kosdaq, reference_date)

    def get_business_days(self, start: date, end: date) -> list[date]:
        clipped_end = min(end, self._cutoff_date)
        if start > clipped_end:
            return []
        return self._base.get_business_days(start, clipped_end)
