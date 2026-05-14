from __future__ import annotations

from datetime import date

import pandas as pd
from pykrx import stock

from .base import DataSource
from .errors import DataSourceError

KOSPI200_INDEX_CODE = "1028"


def _to_yyyymmdd(d: date | None) -> str | None:
    return d.strftime("%Y%m%d") if d is not None else None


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
        raise NotImplementedError  # 다음 slice에서 구현
