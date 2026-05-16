from __future__ import annotations

import os
from datetime import date

import pandas as pd
from pykrx import stock

from .base import DataSource
from .errors import DataSourceError

KOSPI200_INDEX_CODE = "1028"
_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]
_PYKRX_TO_ENGLISH = {
    "시가": "open",
    "고가": "high",
    "저가": "low",
    "종가": "close",
    "거래량": "volume",
}
_PYKRX_INVESTOR_TO_ENGLISH = {
    "외국인합계": "foreign_net_buy",
    "기관합계": "institution_net_buy",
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
        self._investor_cache: dict[tuple[str, date, date], pd.DataFrame] = {}
        self._business_days_cache: dict[tuple[date, date], list[date]] = {}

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

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)
        fromdate = _to_yyyymmdd(start)
        todate = _to_yyyymmdd(end)
        query = f"get_ohlcv(tickers=[{len(tickers)} items], start={start}, end={end})"

        # 지연 import — data_sources→nodes 임포트 순환 회피
        from ..nodes.progress import report_progress

        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            key = (ticker, start, end)
            cached = self._ohlcv_cache.get(key)
            if cached is not None:
                frames.append(cached)
                report_progress(i, total, label="OHLCV")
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
            report_progress(i, total, label="OHLCV")
        return pd.concat(frames, ignore_index=True)

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=["ticker", "market_cap"])
        ref = reference_date or date.today()
        ref_str = _to_yyyymmdd(ref)
        query = f"get_market_cap(tickers=[{len(tickers)} items], reference_date={ref!r})"
        try:
            raw = stock.get_market_cap(ref_str)
        except Exception as e:
            raise DataSourceError(source="pykrx", query=query, cause=e) from e
        if raw.empty:
            raise DataSourceError(
                source="pykrx",
                query=query,
                cause=RuntimeError(
                    "KRX returned empty market cap data — KRX API likely degraded"
                ),
            )
        df = raw.reset_index().rename(columns={"시가총액": "market_cap"})
        if "티커" in df.columns:
            df = df.rename(columns={"티커": "ticker"})
        df = df[df["ticker"].isin(tickers)]
        return df[["ticker", "market_cap"]].reset_index(drop=True)

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=["ticker", "name"])
        query = f"get_ticker_names(tickers=[{len(tickers)} items])"
        rows: list[dict[str, str]] = []
        for ticker in tickers:
            try:
                name = stock.get_market_ticker_name(ticker)
            except Exception as e:
                raise DataSourceError(source="pykrx", query=query, cause=e) from e
            if not name:
                continue  # 존재하지 않는 ticker는 결과에서 제외
            rows.append({"ticker": ticker, "name": name})
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        ref_str = _to_yyyymmdd(reference_date)
        markets = ["KOSPI", "KOSDAQ"] if include_kosdaq else ["KOSPI"]
        query = f"get_all_tickers(include_kosdaq={include_kosdaq}, reference_date={reference_date!r})"

        rows: list[dict[str, str]] = []
        try:
            for market in markets:
                tickers = stock.get_market_ticker_list(ref_str, market=market)
                for ticker in tickers:
                    rows.append(
                        {"ticker": ticker, "name": stock.get_market_ticker_name(ticker)}
                    )
        except Exception as e:
            raise DataSourceError(source="pykrx", query=query, cause=e) from e
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_business_days(self, start: date, end: date) -> list[date]:
        key = (start, end)
        cached = self._business_days_cache.get(key)
        if cached is not None:
            return cached
        query = f"get_business_days(start={start}, end={end})"
        try:
            raw = stock.get_index_ohlcv_by_date(
                _to_yyyymmdd(start), _to_yyyymmdd(end), "1001"
            )
        except Exception as e:
            raise DataSourceError(source="pykrx", query=query, cause=e) from e
        days = [pd.Timestamp(idx).date() for idx in raw.index]
        self._business_days_cache[key] = days
        return days

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        fromdate = _to_yyyymmdd(start)
        todate = _to_yyyymmdd(end)
        query = f"get_investor_net_buy(tickers=[{len(tickers)} items], start={start}, end={end})"

        # 미인증 상태면 첫 호출 시점에 명확한 에러로 빠르게 알림.
        # KRX_ID/KRX_PW 환경변수가 없으면 pykrx의 build_krx_session이 None을 반환.
        if not os.environ.get("KRX_ID") or not os.environ.get("KRX_PW"):
            raise DataSourceError(
                source="pykrx",
                query=query,
                cause=RuntimeError(
                    "외국인/기관 순매수는 KRX 회원 인증이 필요합니다 — "
                    "backend/.env에 KRX_ID / KRX_PW를 채우고 백엔드를 재시작하세요. "
                    "(회원 가입: https://data.krx.co.kr)"
                ),
            )

        from ..nodes.progress import report_progress

        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            report_progress(i, total, label="수급")
            key = (ticker, start, end)
            cached = self._investor_cache.get(key)
            if cached is not None:
                if len(cached) > 0:
                    frames.append(cached)
                continue
            try:
                raw = stock.get_market_trading_value_by_date(fromdate, todate, ticker)
            except Exception as e:
                raise DataSourceError(source="pykrx", query=query, cause=e) from e
            if raw.empty:
                # 종목별 빈 응답 — 상장폐지/거래정지/신규상장/요청 범위 외 등 정상 케이스.
                # 캐시에 빈 frame 저장하여 재호출 방지, 다음 ticker로 진행.
                self._investor_cache[key] = pd.DataFrame(columns=_INVESTOR_COLUMNS)
                continue
            df = raw.rename(columns=_PYKRX_INVESTOR_TO_ENGLISH).reset_index()
            if "날짜" in df.columns:
                df = df.rename(columns={"날짜": "date"})
            elif "index" in df.columns:
                df = df.rename(columns={"index": "date"})
            df["ticker"] = ticker
            normalized = df[_INVESTOR_COLUMNS]
            self._investor_cache[key] = normalized
            frames.append(normalized)
        if not frames:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        return pd.concat(frames, ignore_index=True)
