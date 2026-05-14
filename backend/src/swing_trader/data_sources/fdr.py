"""FinanceDataReader 기반 DataSource.

pykrx의 KRX 호출이 (라이브러리/서버 호환성 이유로) 깨질 때를 대비한 대안 어댑터.
KOSPI200은 "코스피 전체 시가총액 상위 200 종목"으로 근사한다 — 진정한 KOSPI200
지수 편입 룰(시총 + 유동성 + 산업 가중)과 약간 차이가 있지만 MVP 0/1에는 충분.
"""

from __future__ import annotations

from datetime import date

import FinanceDataReader as fdr
import pandas as pd

from .base import DataSource
from .errors import DataSourceError

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_FDR_TO_ENGLISH = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Volume": "volume",
}


def _normalize_ohlcv_frame(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    df = raw.rename(columns=_FDR_TO_ENGLISH).reset_index()
    if "Date" in df.columns:
        df = df.rename(columns={"Date": "date"})
    df["ticker"] = ticker
    return df[_OHLCV_COLUMNS]


class FinanceDataReaderDataSource(DataSource):
    """FinanceDataReader 기반. 인스턴스 단위 메모리 캐시는 PyKrxDataSource와 동일 정책."""

    def __init__(self) -> None:
        self._kospi200_cache: dict[date | None, pd.DataFrame] = {}
        self._ohlcv_cache: dict[tuple[str, date, date], pd.DataFrame] = {}

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        if reference_date in self._kospi200_cache:
            return self._kospi200_cache[reference_date]

        query = f"get_kospi200(reference_date={reference_date!r})"
        try:
            kospi = fdr.StockListing("KOSPI")
        except Exception as e:
            raise DataSourceError(source="fdr", query=query, cause=e) from e

        top200 = kospi.nlargest(200, "Marcap")[["Code", "Name"]].rename(
            columns={"Code": "ticker", "Name": "name"}
        )
        df = top200.reset_index(drop=True)
        self._kospi200_cache[reference_date] = df
        return df

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)

        query = f"get_ohlcv(tickers=[{len(tickers)} items], start={start}, end={end})"
        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            key = (ticker, start, end)
            cached = self._ohlcv_cache.get(key)
            if cached is not None:
                frames.append(cached)
                continue
            try:
                raw = fdr.DataReader(ticker, start, end)
            except Exception as e:
                raise DataSourceError(source="fdr", query=query, cause=e) from e
            normalized = _normalize_ohlcv_frame(raw, ticker)
            self._ohlcv_cache[key] = normalized
            frames.append(normalized)
        return pd.concat(frames, ignore_index=True)
