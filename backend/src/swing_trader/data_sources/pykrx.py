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
    """pykrx (KRX 공식 무료) 기반 데이터 소스. MVP 0 ~ MVP 1 용.

    인스턴스 단위 메모리 캐시: 같은 인스턴스를 통해 동일 인자로 호출하면
    pykrx 외부 호출을 한 번만 한다. Pipeline 1회 실행 단위로 인스턴스를
    공유하면 노드 간 중복 fetch가 방지된다. (MVP 2에서 SQLite/Parquet
    캐시로 교체될 두 번째 adapter.)
    """

    def __init__(self) -> None:
        self._kospi200_cache: dict[date | None, pd.DataFrame] = {}
        self._ohlcv_cache: dict[tuple[str, date, date], pd.DataFrame] = {}

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        if reference_date in self._kospi200_cache:
            return self._kospi200_cache[reference_date]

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

        df = pd.DataFrame(rows, columns=["ticker", "name"])
        self._kospi200_cache[reference_date] = df
        return df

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

        frames: list[pd.DataFrame] = []
        for ticker in tickers:
            key = (ticker, start, end)
            cached = self._ohlcv_cache.get(key)
            if cached is not None:
                frames.append(cached)
                continue
            try:
                normalized = _normalize_ohlcv_frame(
                    stock.get_market_ohlcv_by_date(fromdate, todate, ticker),
                    ticker,
                )
            except Exception as e:
                raise DataSourceError(source="pykrx", query=query, cause=e) from e
            self._ohlcv_cache[key] = normalized
            frames.append(normalized)
        return pd.concat(frames, ignore_index=True)
