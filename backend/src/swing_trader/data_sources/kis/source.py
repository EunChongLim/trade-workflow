"""KisDataSource — KIS Open API 기반 ``DataSource`` 어댑터 (Phase 1, ADR 0004).

데이터 전용(주문 엔드포인트 코드 없음). ``CachedDataSource``가 이 인스턴스를
감싸 디스크 캐시. 종목 루프는 ``report_progress``/``raise_if_cancelled``로
협력적 중단(직전 작업 패턴 그대로). 주가는 수정주가(FID_ORG_ADJ_PRC=0).
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from collections.abc import Callable

from ..base import DataSource
from ..errors import DataSourceError
from ._master import MasterRow, build_master_index
from ...nodes.errors import PipelineCancelledError
from ...nodes.progress import raise_if_cancelled, report_progress

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = [
    "ticker", "date", "foreign_net_buy", "institution_net_buy"
]
_OHLCV_PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
_OHLCV_TR = "FHKST03010100"
_INVESTOR_PATH = "/uapi/domestic-stock/v1/quotations/inquire-investor"
_INVESTOR_TR = "FHKST01010900"
_PRICE_PATH = "/uapi/domestic-stock/v1/quotations/inquire-price"
_PRICE_TR = "FHKST01010100"
_PAGE_MAX = 100

# 영업일 유도용 기준종목 (ADR 0004): 광범위 프록시.
# KODEX 200 ETF는 상장(2002-10-14) 이후만 커버 → 그 이전 범위는 장수명
# 종목(삼성전자, 1975 상장)으로 폴백.
_KODEX200 = "069500"
_KODEX200_LISTED = date(2002, 10, 14)
_LONG_HISTORY = "005930"


class _Client(Protocol):
    def get(self, path: str, tr_id: str, params: dict[str, Any]) -> dict[str, Any]: ...


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def _f(v: Any) -> float:
    try:
        return float(str(v).replace(",", "").strip() or 0.0)
    except (TypeError, ValueError):
        return 0.0


_KOSPI200_INDEX_CODE = "1028"


def _default_kospi200_loader(reference_date: date | None) -> list[str]:
    """KOSPI200 구성종목 티커 — pykrx 지수 deposit 단일 호출.

    좁게 격리된 의도적 예외(ADR 0004): KIS .mst는 정확한 KOSPI200 멤버십을
    못 준다. 이 한 곳에서만 pykrx를 쓰며(저빈도 단일 호출, 보고된 버그의
    per-ticker 700루프와 다름), OHLCV 등 스캔 경로는 전부 KIS 유지.
    """
    from pykrx import stock

    d = reference_date.strftime("%Y%m%d") if reference_date is not None else None
    return list(stock.get_index_portfolio_deposit_file(_KOSPI200_INDEX_CODE, d))


class KisDataSource(DataSource):
    def __init__(
        self,
        client: _Client,
        *,
        cache_dir: Path | None = None,
        master_loader: Callable[[], list[MasterRow]] | None = None,
        kospi200_loader: Callable[[date | None], list[str]] | None = None,
    ) -> None:
        self._c = client
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._ohlcv_cache: dict[tuple[str, date, date], pd.DataFrame] = {}
        self._master_loader = master_loader
        self._master_cache: list[MasterRow] | None = None
        self._kospi200_loader = kospi200_loader or _default_kospi200_loader

    @classmethod
    def from_env(cls, cache_dir: Path) -> KisDataSource:
        """``.env``의 KIS 자격증명으로 토큰매니저+클라이언트를 조립.

        Phase 1은 **실전 데이터 키 전용**(ADR 0004). ``KIS_DATA_ENV``로
        도메인 전환(기본 live). 키 미설정 시 명확한 에러.
        """
        from ._client import KisClient
        from ._token import KisTokenManager

        app_key = os.environ.get("KIS_DATA_APP_KEY", "")
        app_secret = os.environ.get("KIS_DATA_APP_SECRET", "")
        if not app_key or not app_secret:
            raise DataSourceError(
                source="kis",
                query="from_env",
                cause=RuntimeError(
                    "KIS_DATA_APP_KEY / KIS_DATA_APP_SECRET 미설정 — "
                    "backend/.env에 실전 데이터 키를 채우세요 (.env.example 참고). "
                    "모의 키는 Phase 2 전용이라 여기 넣지 마세요."
                ),
            )
        env = os.environ.get("KIS_DATA_ENV", "live").strip().lower()
        base_url = (
            "https://openapivts.koreainvestment.com:29443"
            if env == "mock"
            else "https://openapi.koreainvestment.com:9443"
        )
        cache_dir = Path(cache_dir)
        token_mgr = KisTokenManager(
            app_key,
            app_secret,
            base_url=base_url,
            cache_path=cache_dir / "kis_token.json",
        )
        client = KisClient(
            token_mgr,
            base_url=base_url,
            app_key=app_key,
            app_secret=app_secret,
        )
        return cls(client, cache_dir=cache_dir)

    def _master(self) -> list[MasterRow]:
        if self._master_cache is None:
            if self._master_loader is not None:
                self._master_cache = self._master_loader()
            elif self._cache_dir is not None:
                self._master_cache = build_master_index(self._cache_dir)
            else:
                raise DataSourceError(
                    source="kis",
                    query="stock master file",
                    cause=RuntimeError(
                        "KisDataSource needs cache_dir or master_loader for "
                        "universe queries"
                    ),
                )
        return self._master_cache

    # ---- OHLCV ----

    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_OHLCV_COLUMNS)
        query = f"get_ohlcv(tickers=[{len(tickers)} items], start={start}, end={end})"
        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            raise_if_cancelled()
            key = (ticker, start, end)
            cached = self._ohlcv_cache.get(key)
            if cached is not None:
                frames.append(cached)
                report_progress(i, total, label="OHLCV")
                continue
            try:
                rows = self._fetch_ohlcv_paged(ticker, start, end)
            except PipelineCancelledError:
                raise
            except DataSourceError:
                raise_if_cancelled()
                raise
            except Exception as e:
                raise_if_cancelled()
                raise DataSourceError(source="kis", query=query, cause=e) from e
            normalized = _normalize_ohlcv(rows, ticker)
            self._ohlcv_cache[key] = normalized
            frames.append(normalized)
            report_progress(i, total, label="OHLCV")
        return pd.concat(frames, ignore_index=True)

    def _fetch_ohlcv_paged(
        self, ticker: str, start: date, end: date
    ) -> dict[str, tuple[float, float, float, float, int]]:
        acc: dict[str, tuple[float, float, float, float, int]] = {}
        cur_end = end
        start_s = _ymd(start)
        while cur_end >= start:
            raise_if_cancelled()
            body = self._c.get(
                _OHLCV_PATH,
                _OHLCV_TR,
                {
                    "FID_COND_MRKT_DIV_CODE": "J",
                    "FID_INPUT_ISCD": ticker,
                    "FID_INPUT_DATE_1": start_s,
                    "FID_INPUT_DATE_2": _ymd(cur_end),
                    "FID_PERIOD_DIV_CODE": "D",
                    "FID_ORG_ADJ_PRC": "0",  # 수정주가 (ADR 0004)
                },
            )
            out2 = [r for r in (body.get("output2") or []) if r.get("stck_bsop_date")]
            if not out2:
                break
            for r in out2:
                d = r["stck_bsop_date"]
                acc[d] = (
                    _f(r.get("stck_oprc")),
                    _f(r.get("stck_hgpr")),
                    _f(r.get("stck_lwpr")),
                    _f(r.get("stck_clpr")),
                    int(_f(r.get("acml_vol"))),
                )
            earliest = min(r["stck_bsop_date"] for r in out2)
            if len(out2) < _PAGE_MAX or earliest <= start_s:
                break
            cur_end = (
                date(int(earliest[:4]), int(earliest[4:6]), int(earliest[6:8]))
                - timedelta(days=1)
            )
        return acc

    # ---- 미구현 (후속 슬라이스) ----

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        query = (
            f"get_investor_net_buy(tickers=[{len(tickers)} items], "
            f"start={start}, end={end})"
        )
        s, e = _ymd(start), _ymd(end)
        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            report_progress(i, total, label="수급")  # 상단(try 밖) — 중지 우선
            try:
                body = self._c.get(
                    _INVESTOR_PATH,
                    _INVESTOR_TR,
                    {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": ticker},
                )
            except PipelineCancelledError:
                raise
            except DataSourceError:
                raise_if_cancelled()
                raise
            except Exception as ex:
                raise_if_cancelled()
                raise DataSourceError(source="kis", query=query, cause=ex) from ex
            rows = [
                {
                    "ticker": ticker,
                    "date": pd.Timestamp(d),
                    "foreign_net_buy": int(_f(r.get("frgn_ntby_tr_pbmn"))),
                    "institution_net_buy": int(_f(r.get("orgn_ntby_tr_pbmn"))),
                }
                for r in (body.get("output") or [])
                if (d := r.get("stck_bsop_date")) and s <= d <= e
            ]
            if rows:
                frames.append(pd.DataFrame(rows, columns=_INVESTOR_COLUMNS))
        if not frames:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        return pd.concat(frames, ignore_index=True)

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=["ticker", "market_cap"])
        # KIS inquire-price는 현재 스냅샷만 제공(과거 시점 시총 없음) —
        # reference_date는 호출 의미상 받지만 값은 현재가 기준(ADR 0004 함의).
        query = f"get_market_cap(tickers=[{len(tickers)} items])"
        total = len(tickers)
        rows: list[dict[str, Any]] = []
        for i, ticker in enumerate(tickers, 1):
            report_progress(i, total, label="시총")
            try:
                body = self._c.get(
                    _PRICE_PATH,
                    _PRICE_TR,
                    {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": ticker},
                )
            except PipelineCancelledError:
                raise
            except DataSourceError:
                raise_if_cancelled()
                raise
            except Exception as ex:
                raise_if_cancelled()
                raise DataSourceError(source="kis", query=query, cause=ex) from ex
            out = body.get("output") or {}
            avls = out.get("hts_avls")
            if avls in (None, "", "0"):
                continue  # 미존재/응답없음 ticker는 결과에서 제외
            # hts_avls 단위는 억원 → 원 환산(기존 pykrx 시총=원 의미 유지)
            rows.append(
                {"ticker": ticker, "market_cap": int(_f(avls) * 10**8)}
            )
        return pd.DataFrame(rows, columns=["ticker", "market_cap"])

    def get_business_days(self, start: date, end: date) -> list[date]:
        cached = self._read_bdays_cache()
        if (
            cached is not None
            and cached[0] <= start
            and cached[1] >= end
        ):
            return [d for d in cached[2] if start <= d <= end]

        fstart = min(start, cached[0]) if cached else start
        fend = max(end, cached[1]) if cached else end
        ref = _KODEX200 if fstart >= _KODEX200_LISTED else _LONG_HISTORY
        ohlcv = self.get_ohlcv([ref], fstart, fend)
        if len(ohlcv) > 0:
            days = sorted(
                {pd.Timestamp(t).date() for t in ohlcv["date"]}
            )
        else:
            days = []
        self._write_bdays_cache(fstart, fend, days)
        return [d for d in days if start <= d <= end]

    def _bdays_cache_path(self) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / "kis_business_days.json"

    def _read_bdays_cache(self) -> tuple[date, date, list[date]] | None:
        p = self._bdays_cache_path()
        if p is None or not p.exists():
            return None
        try:
            raw = json.loads(p.read_text())
            return (
                date.fromisoformat(raw["start"]),
                date.fromisoformat(raw["end"]),
                [date.fromisoformat(d) for d in raw["days"]],
            )
        except (ValueError, KeyError, OSError):
            return None

    def _write_bdays_cache(
        self, start: date, end: date, days: list[date]
    ) -> None:
        p = self._bdays_cache_path()
        if p is None:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "days": [d.isoformat() for d in days],
                }
            )
        )

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        markets = {"KOSPI"} | ({"KOSDAQ"} if include_kosdaq else set())
        # 그룹코드 "ST"(주권=보통주/우선주)만 — ETF/ETN/리츠/펀드 제외해
        # 기존 "전체시장" 종목 유니버스 의미 유지(ADR 0004).
        rows = [
            {"ticker": r.ticker, "name": r.name}
            for r in self._master()
            if r.market in markets and r.group_code == "S"
        ]
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        if not tickers:
            return pd.DataFrame(columns=["ticker", "name"])
        by_code = {r.ticker: r.name for r in self._master()}
        rows = [
            {"ticker": t, "name": by_code[t]}
            for t in tickers
            if t in by_code  # 존재하지 않는 ticker는 결과에서 제외
        ]
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        # 구성종목 = pykrx 지수 deposit(좁게 격리된 의도적 예외, ADR 0004 —
        # KIS .mst는 정확한 멤버십 불가). 이름 = KIS 마스터로 매핑.
        # 실패 시 침묵 오염 대신 명확한 에러.
        try:
            tickers = self._kospi200_loader(reference_date)
        except Exception as e:
            raise DataSourceError(
                source="kis", query="get_kospi200", cause=e
            ) from e
        by_code = {r.ticker: r.name for r in self._master()}
        rows = [
            {"ticker": t, "name": by_code.get(t, "")} for t in tickers
        ]
        return pd.DataFrame(rows, columns=["ticker", "name"])


def _normalize_ohlcv(
    acc: dict[str, tuple[float, float, float, float, int]], ticker: str
) -> pd.DataFrame:
    if not acc:
        return pd.DataFrame(columns=_OHLCV_COLUMNS)
    rows = []
    for d in sorted(acc):
        o, h, lo, c, v = acc[d]
        rows.append(
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": v,
            }
        )
    return pd.DataFrame(rows, columns=_OHLCV_COLUMNS)
