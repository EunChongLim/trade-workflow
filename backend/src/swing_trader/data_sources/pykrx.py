from __future__ import annotations

from datetime import date

import pandas as pd
from pykrx import stock

from .base import DataSource
from .errors import DataSourceError

KOSPI200_INDEX_CODE = "1028"
_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_PYKRX_TO_ENGLISH = {
    "시가": "open",
    "고가": "high",
    "저가": "low",
    "종가": "close",
    "거래량": "volume",
}


def _to_yyyymmdd(d: date | None) -> str | None:
    return d.strftime("%Y%m%d") if d is not None else None


def _normalize_ohlcv_frame(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    df = raw.rename(columns=_PYKRX_TO_ENGLISH).reset_index()
    # 인덱스 컬럼 이름은 pykrx 버전에 따라 "날짜" 또는 "index" 등 → "date"로 통일
    if "날짜" in df.columns:
        df = df.rename(columns={"날짜": "date"})
    elif "index" in df.columns:
        df = df.rename(columns={"index": "date"})
    df["ticker"] = ticker
    return df[_OHLCV_COLUMNS]


class PyKrxDataSource(DataSource):
    """pykrx (KRX 공식 무료) 기반 데이터 소스. MVP 0 ~ MVP 1 용."""

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        query = f"get_kospi200(reference_date={reference_date!r})"
        try:
            tickers = stock.get_index_portfolio_deposit_file(
                KOSPI200_INDEX_CODE,
                _to_yyyymmdd(reference_date),
            )
            rows = [
                {"ticker": ticker, "name": stock.get_market_ticker_name(ticker)}
                for ticker in tickers
            ]
        except Exception as e:
            raise DataSourceError(source="pykrx", query=query, cause=e) from e
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)
        fromdate = _to_yyyymmdd(start)
        todate = _to_yyyymmdd(end)
        query = (
            f"get_ohlcv(tickers=[{len(tickers)} items], start={start}, end={end})"
        )
        try:
            frames = [
                _normalize_ohlcv_frame(
                    stock.get_market_ohlcv_by_date(fromdate, todate, ticker),
                    ticker,
                )
                for ticker in tickers
            ]
        except Exception as e:
            raise DataSourceError(source="pykrx", query=query, cause=e) from e
        return pd.concat(frames, ignore_index=True)
