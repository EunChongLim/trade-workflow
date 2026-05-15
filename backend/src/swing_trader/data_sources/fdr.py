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
        self._business_days_cache: dict[tuple[date, date], list[date]] = {}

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

    def get_business_days(self, start: date, end: date) -> list[date]:
        key = (start, end)
        cached = self._business_days_cache.get(key)
        if cached is not None:
            return cached
        query = f"get_business_days(start={start}, end={end})"
        try:
            raw = fdr.DataReader("KS11", start, end)
        except Exception as e:
            raise DataSourceError(source="fdr", query=query, cause=e) from e
        days = [pd.Timestamp(idx).date() for idx in raw.index]
        self._business_days_cache[key] = days
        return days

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        # FinanceDataReader는 종목별 일별 투자자별 데이터를 제공하지 않음.
        # 외국인/기관 노드를 사용하려면 PyKrxDataSource로 교체 필요.
        raise NotImplementedError(
            "FinanceDataReaderDataSource does not support investor net buy data; "
            "use PyKrxDataSource instead"
        )

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        # FDR ``StockListing``은 최신 시가총액만 제공 — ``reference_date``는 MVP 1에서
        # 무시(최신 사용). Phase 2에서 시점별 시총이 필요하면 별도 데이터 소스로 보강.
        if not tickers:
            return pd.DataFrame(columns=["ticker", "market_cap"])
        query = f"get_market_cap(tickers=[{len(tickers)} items], reference_date={reference_date!r})"
        try:
            kospi = fdr.StockListing("KOSPI")
            kosdaq = fdr.StockListing("KOSDAQ")
        except Exception as e:
            raise DataSourceError(source="fdr", query=query, cause=e) from e
        merged = pd.concat([kospi, kosdaq], ignore_index=True)
        df = merged.rename(columns={"Code": "ticker", "Marcap": "market_cap"})
        df = df[df["ticker"].isin(tickers)]
        return df[["ticker", "market_cap"]].reset_index(drop=True)

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=["ticker", "name"])
        query = f"get_ticker_names(tickers=[{len(tickers)} items])"
        try:
            kospi = fdr.StockListing("KOSPI")
            kosdaq = fdr.StockListing("KOSDAQ")
        except Exception as e:
            raise DataSourceError(source="fdr", query=query, cause=e) from e
        merged = pd.concat([kospi, kosdaq], ignore_index=True)
        df = merged.rename(columns={"Code": "ticker", "Name": "name"})
        df = df[df["ticker"].isin(tickers)]
        return df[["ticker", "name"]].reset_index(drop=True)

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        # FDR ``StockListing``은 시점 인자를 지원하지 않음 — ``reference_date``는 무시(최신).
        query = (
            f"get_all_tickers(include_kosdaq={include_kosdaq},"
            f" reference_date={reference_date!r})"
        )
        try:
            kospi = fdr.StockListing("KOSPI")
            kosdaq = fdr.StockListing("KOSDAQ") if include_kosdaq else None
        except Exception as e:
            raise DataSourceError(source="fdr", query=query, cause=e) from e
        frames = [kospi] if kosdaq is None else [kospi, kosdaq]
        merged = pd.concat(frames, ignore_index=True)
        df = merged.rename(columns={"Code": "ticker", "Name": "name"})
        return df[["ticker", "name"]].reset_index(drop=True)
