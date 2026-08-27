"""KisDataSource — KIS Open API 기반 ``DataSource`` 어댑터 (Phase 1, ADR 0004).

데이터 전용(주문 엔드포인트 코드 없음). ``CachedDataSource``가 이 인스턴스를
감싸 디스크 캐시. 종목 루프는 ``report_progress``/``raise_if_cancelled``로
협력적 중단(직전 작업 패턴 그대로). 주가는 수정주가(FID_ORG_ADJ_PRC=0).
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from collections.abc import Callable

from ..base import DataSource
from ..errors import DataSourceError
from ..intraday import (
    INTRADAY_COLUMNS,
    INTRADAY_TIMEFRAMES,
    IntradayHistoryLimitError,
    label_to_ts,
    resample_intraday,
)
from ..settle import KST, last_settled_date, now_kst
from ._master import MasterRow, build_master_index
from ...nodes.errors import PipelineCancelledError
from ...nodes.progress import raise_if_cancelled, report_progress

_OHLCV_COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]
_INVESTOR_COLUMNS = [
    "ticker", "date", "foreign_net_buy", "institution_net_buy"
]
_OHLCV_PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
_OHLCV_TR = "FHKST03010100"
# ADR 0004 "추가 — 2026-05-25": investor endpoint를 과거 조회 가능한 FHPTJ04160001로
# 교체 (FHKST01010900은 호출 시점 기준 최근 30영업일치만 반환해 backtest 불가).
_INVESTOR_PATH = "/uapi/domestic-stock/v1/quotations/investor-trade-by-stock-daily"
_INVESTOR_TR = "FHPTJ04160001"
_INVESTOR_PAGE_MAX = 30  # FHPTJ04160001 응답 페이지 최대 30영업일
_OHLCV_PAGE_MAX = 100
# 지수 OHLCV — Sheet 71 (FHKUP03500100). 모의/실전 둘 다 지원.
_INDEX_OHLCV_PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice"
_INDEX_OHLCV_TR = "FHKUP03500100"
_INDEX_OHLCV_PAGE_MAX = 50
_INDEX_COLUMNS = ["date", "open", "high", "low", "close", "volume"]

# 일별분봉 — Sheet 38 (FHKST03010230). 실전 키 전용, 서버 보관 약 1년,
# 1콜 최대 120건, (FID_INPUT_DATE_1, FID_INPUT_HOUR_1) 이하 최신순 역방향.
# 라벨 실측·ts 매핑 근거는 data_sources/intraday.py 모듈 docstring.
_INTRADAY_PATH = "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice"
_INTRADAY_TR = "FHKST03010230"
_INTRADAY_PAGE_MAX = 120
_INTRADAY_HISTORY_DAYS = 365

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


def _normalize_intraday(
    rows: dict[tuple[str, str], tuple[float, float, float, float, int]],
    ticker: str,
) -> pd.DataFrame:
    """(날짜, 라벨) 누적 → ts(bar_close) long form. ts 오름차순."""
    records = [
        {
            "ticker": ticker,
            "ts": label_to_ts(
                date(int(d[:4]), int(d[4:6]), int(d[6:8])), label
            ),
            "open": o,
            "high": h,
            "low": lo,
            "close": c,
            "volume": v,
        }
        for (d, label), (o, h, lo, c, v) in rows.items()
    ]
    df = pd.DataFrame(records, columns=INTRADAY_COLUMNS)
    if len(df) > 0:
        df = df.sort_values("ts").reset_index(drop=True)
    return df


class KisDataSource(DataSource):
    def __init__(
        self,
        client: _Client,
        *,
        cache_dir: Path | None = None,
        master_loader: Callable[[], list[MasterRow]] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._c = client
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        # 확정 경계 판정용 시계 — 테스트가 장중/장후를 결정적으로 재현하도록 주입 가능
        self._now_fn = now_fn or now_kst
        self._ohlcv_cache: dict[tuple[str, date, date], pd.DataFrame] = {}
        self._master_loader = master_loader
        self._master_cache: list[MasterRow] | None = None

    @property
    def client(self) -> _Client:
        # 설정 PUT이 동시 in-flight 캡을 라이브 적용할 공유 클라이언트 노출
        # (ADR 0004 "추가"). 데이터 연산이 아니라 DataSource ABC엔 안 올림.
        return self._c

    @staticmethod
    def _client_from_env(cache_dir: Path):
        """현재 ``os.environ``의 KIS_DATA_* 자격증명으로 토큰매니저+클라이언트 조립.

        기동(from_env)과 핫리로드(reload_client_from_env)가 공유하는 단일 조립
        경로 — 키 미설정 시 명확한 에러.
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
        return KisClient(
            token_mgr,
            base_url=base_url,
            app_key=app_key,
            app_secret=app_secret,
        )

    @classmethod
    def from_env(cls, cache_dir: Path) -> KisDataSource:
        """``.env``의 KIS 자격증명으로 토큰매니저+클라이언트를 조립.

        Phase 1은 **실전 데이터 키 전용**(ADR 0004). ``KIS_DATA_ENV``로
        도메인 전환(기본 live). 키 미설정 시 명확한 에러.
        """
        cache_dir = Path(cache_dir)
        return cls(cls._client_from_env(cache_dir), cache_dir=cache_dir)

    def reload_client_from_env(self) -> None:
        """KIS_DATA_* 자격증명 핫리로드 — 현재 os.environ으로 클라이언트 재조립·교체.

        설정 모달의 env-keys PUT/DELETE가 부른다(이슈 07 후속). **제자리 교체**인
        이유: CachedDataSource·사용자 스토어·스케줄러가 전부 이 인스턴스를 감싸고
        있어 인스턴스째 바꾸면 기존 참조가 옛 키에 남는다. 진행 중이던 요청은 옛
        클라이언트로 완주하고, 다음 호출부터 새 클라이언트가 쓰인다. 조립 실패
        (키 미설정 등) 시 예외를 올리고 기존 클라이언트를 무손상 유지한다.

        주의: 새 클라이언트의 동시 in-flight 캡은 생성 기본값이다 — 설정의
        max_inflight 재적용은 호출자(kis_reload 배선) 몫.
        """
        if self._cache_dir is None:
            raise DataSourceError(
                source="kis",
                query="reload_client_from_env",
                cause=RuntimeError(
                    "cache_dir 없이 조립된 KisDataSource는 핫리로드할 수 없다"
                ),
            )
        self._c = self._client_from_env(self._cache_dir)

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
        # 미확정 구간(오늘 봉 등)을 포함하면 프로세스 메모리에도 재사용하지 않는다 —
        # 오전 11시에 담아 둔 미완성 봉을 15:40 EOD가 그대로 "오늘 종가"로 읽는
        # 경로를 차단 (디스크 캐시 가드와 같은 경계, `data_sources/settle.py`).
        memoizable = end <= last_settled_date(self._now_fn())
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            raise_if_cancelled()
            key = (ticker, start, end)
            cached = self._ohlcv_cache.get(key) if memoizable else None
            if cached is not None:
                frames.append(cached)
                report_progress(i, total, label="KIS 실호출(OHLCV)")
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
            if memoizable:
                self._ohlcv_cache[key] = normalized
            frames.append(normalized)
            report_progress(i, total, label="KIS 실호출(OHLCV)")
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
            if len(out2) < _OHLCV_PAGE_MAX or earliest <= start_s:
                break
            cur_end = (
                date(int(earliest[:4]), int(earliest[4:6]), int(earliest[6:8]))
                - timedelta(days=1)
            )
        return acc

    # ---- 분봉 OHLCV (ADR 0014) ----

    def get_intraday_ohlcv(
        self,
        tickers: list[str],
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        if timeframe not in INTRADAY_TIMEFRAMES:
            raise ValueError(
                f"지원하지 않는 분봉 단위 {timeframe!r} — "
                f"{sorted(INTRADAY_TIMEFRAMES)} 중 하나여야 한다"
            )
        if not tickers:
            return pd.DataFrame(columns=INTRADAY_COLUMNS)
        query = (
            f"get_intraday_ohlcv(tickers=[{len(tickers)} items], "
            f"start={start}, end={end}, timeframe={timeframe})"
        )
        now = self._now_fn().astimezone(KST)
        history_floor = now.date() - timedelta(days=_INTRADAY_HISTORY_DAYS)
        if start.date() < history_floor:
            raise IntradayHistoryLimitError(
                source="kis",
                query=query,
                cause=RuntimeError(
                    f"KIS 일별분봉은 약 1년({history_floor} 이후)만 보관합니다 — "
                    f"start={start.date()}는 조회 불가. 구간을 좁히거나 일봉으로 "
                    "검증하세요 (조용한 절단 대신 명시 거부, ADR 0014)."
                ),
            )
        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            raise_if_cancelled()
            try:
                rows = self._fetch_intraday_paged(ticker, start, end)
            except PipelineCancelledError:
                raise
            except DataSourceError:
                raise_if_cancelled()
                raise
            except Exception as e:
                raise_if_cancelled()
                raise DataSourceError(source="kis", query=query, cause=e) from e
            frames.append(_normalize_intraday(rows, ticker))
            report_progress(i, total, label="KIS 실호출(분봉)")
        df = pd.concat(frames, ignore_index=True)
        if len(df) > 0:
            df = df[(df["ts"] >= start) & (df["ts"] <= end)].reset_index(drop=True)
        return resample_intraday(df, timeframe)

    def _fetch_intraday_paged(
        self, ticker: str, start: datetime, end: datetime
    ) -> dict[tuple[str, str], tuple[float, float, float, float, int]]:
        """(날짜, 라벨) → (o,h,l,c,v). end에서 과거로 120건/콜 역방향 페이지.

        커서 = 마지막 페이지 최이른 라벨(봉 시작 분)의 1분 전. 라벨은 봉 시작
        기준이므로 종료 판정도 봉 시작(= start − 1분)과 비교한다.
        """
        acc: dict[tuple[str, str], tuple[float, float, float, float, int]] = {}
        cursor = end
        floor = start - timedelta(minutes=1)  # ts=start인 봉의 시작 분
        while cursor >= floor:
            raise_if_cancelled()
            body = self._c.get(
                _INTRADAY_PATH,
                _INTRADAY_TR,
                {
                    "FID_COND_MRKT_DIV_CODE": "J",
                    "FID_INPUT_ISCD": ticker,
                    "FID_INPUT_DATE_1": cursor.strftime("%Y%m%d"),
                    "FID_INPUT_HOUR_1": cursor.strftime("%H%M%S"),
                    "FID_PW_DATA_INCU_YN": "Y",
                    "FID_FAKE_TICK_INCU_YN": "N",
                },
            )
            out2 = [
                r
                for r in (body.get("output2") or [])
                if r.get("stck_bsop_date") and r.get("stck_cntg_hour")
            ]
            if not out2:
                break
            for r in out2:
                key = (r["stck_bsop_date"], r["stck_cntg_hour"])
                acc[key] = (
                    _f(r.get("stck_oprc")),
                    _f(r.get("stck_hgpr")),
                    _f(r.get("stck_lwpr")),
                    _f(r.get("stck_prpr")),
                    int(_f(r.get("cntg_vol"))),
                )
            earliest_date, earliest_label = min(
                (r["stck_bsop_date"], r["stck_cntg_hour"]) for r in out2
            )
            earliest_start = datetime(
                int(earliest_date[:4]),
                int(earliest_date[4:6]),
                int(earliest_date[6:8]),
                int(earliest_label[:2]),
                int(earliest_label[2:4]),
                int(earliest_label[4:6]),
            )
            if len(out2) < _INTRADAY_PAGE_MAX or earliest_start <= floor:
                break
            cursor = earliest_start - timedelta(minutes=1)
        return acc

    # ---- 지수 OHLCV ----

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        query = f"get_index_ohlcv(index_code={index_code}, start={start}, end={end})"
        try:
            acc = self._fetch_index_ohlcv_paged(index_code, start, end)
        except DataSourceError:
            raise
        except Exception as e:
            raise DataSourceError(source="kis", query=query, cause=e) from e
        return _normalize_index_ohlcv(acc)

    def _fetch_index_ohlcv_paged(
        self, index_code: str, start: date, end: date
    ) -> dict[str, tuple[float, float, float, float, int]]:
        acc: dict[str, tuple[float, float, float, float, int]] = {}
        cur_end = end
        start_s = _ymd(start)
        while cur_end >= start:
            body = self._c.get(
                _INDEX_OHLCV_PATH,
                _INDEX_OHLCV_TR,
                {
                    "FID_COND_MRKT_DIV_CODE": "U",  # 업종
                    "FID_INPUT_ISCD": index_code,
                    "FID_INPUT_DATE_1": start_s,
                    "FID_INPUT_DATE_2": _ymd(cur_end),
                    "FID_PERIOD_DIV_CODE": "D",
                },
            )
            out2 = [r for r in (body.get("output2") or []) if r.get("stck_bsop_date")]
            if not out2:
                break
            for r in out2:
                d = r["stck_bsop_date"]
                acc[d] = (
                    _f(r.get("bstp_nmix_oprc")),
                    _f(r.get("bstp_nmix_hgpr")),
                    _f(r.get("bstp_nmix_lwpr")),
                    _f(r.get("bstp_nmix_prpr")),
                    int(_f(r.get("acml_vol"))),
                )
            earliest = min(r["stck_bsop_date"] for r in out2)
            if len(out2) < _INDEX_OHLCV_PAGE_MAX or earliest <= start_s:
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
        s = _ymd(start)
        total = len(tickers)
        frames: list[pd.DataFrame] = []
        for i, ticker in enumerate(tickers, 1):
            report_progress(i, total, label="KIS 실호출(수급)")  # 상단(try 밖) — 중지 우선
            try:
                acc = self._fetch_investor_paged(ticker, start, end, s)
            except PipelineCancelledError:
                raise
            except DataSourceError:
                raise_if_cancelled()
                raise
            except Exception as ex:
                raise_if_cancelled()
                raise DataSourceError(source="kis", query=query, cause=ex) from ex
            if acc:
                # ADR 0004 결정 3: 백만원 → 원 단위 변환 (× 1,000,000)
                rows = [
                    {
                        "ticker": ticker,
                        "date": pd.Timestamp(d),
                        "foreign_net_buy": int(_f(f)) * 1_000_000,
                        "institution_net_buy": int(_f(o)) * 1_000_000,
                    }
                    for d, (f, o) in sorted(acc.items())
                ]
                frames.append(pd.DataFrame(rows, columns=_INVESTOR_COLUMNS))
        if not frames:
            return pd.DataFrame(columns=_INVESTOR_COLUMNS)
        return pd.concat(frames, ignore_index=True)

    def _fetch_investor_paged(
        self, ticker: str, start: date, end: date, start_s: str
    ) -> dict[str, tuple[str, str]]:
        # OHLCV `_fetch_ohlcv_paged`와 동형 — FID_INPUT_DATE_1을 줄여가며 페이지.
        # 응답 가장 오래된 일자 ≤ start_s 또는 행<30이면 종료. (ADR 0004 결정 2)
        acc: dict[str, tuple[str, str]] = {}
        cur_end = end
        while cur_end >= start:
            raise_if_cancelled()
            body = self._c.get(
                _INVESTOR_PATH,
                _INVESTOR_TR,
                {
                    "FID_COND_MRKT_DIV_CODE": "J",
                    "FID_INPUT_ISCD": ticker,
                    "FID_INPUT_DATE_1": _ymd(cur_end),
                    "FID_ORG_ADJ_PRC": "",
                    "FID_ETC_CLS_CODE": "1",
                },
            )
            out2 = [r for r in (body.get("output2") or []) if r.get("stck_bsop_date")]
            if not out2:
                break
            for r in out2:
                d = r["stck_bsop_date"]
                if d < start_s:
                    continue
                acc[d] = (
                    r.get("frgn_ntby_tr_pbmn", "0"),
                    r.get("orgn_ntby_tr_pbmn", "0"),
                )
            earliest = min(r["stck_bsop_date"] for r in out2)
            if len(out2) < _INVESTOR_PAGE_MAX or earliest <= start_s:
                break
            cur_end = (
                date(int(earliest[:4]), int(earliest[4:6]), int(earliest[6:8]))
                - timedelta(days=1)
            )
        return acc

    def get_business_days(self, start: date, end: date) -> list[date]:
        """[start, end]의 영업일. 캐시 범위는 *실제로 확보한* 마지막 영업일까지.

        캐시의 ``end``에 **요청 범위**를 적으면 (요청 범위 > 확보 범위)일 때 그
        빈 구간이 이후 영원히 *cache hit 빈 목록*으로 돌아온다 — 오늘 봉이 아직
        없는 상태의 ``get_business_days(오늘, 오늘)`` 한 번이 "오늘은 영업일
        아님"을 굳혀 그날 자동매매를 통째로 없앤다 (감사 §3-3 / P0 #5).
        그래서 ``end``는 언제나 ``max(days)``이고, 그 결과 캐시 불변식
        ``end == max(days)``가 성립한다.

        불변식 덕에 미확보 구간은 항상 캐시 뒤쪽 꼬리 하나뿐 — 앞쪽이 이미
        커버되면 **꼬리만 증분 fetch**한다. 확보 못 한 날을 굳히지 않는 정책이
        매 호출 전 범위 재fetch가 되지 않도록 하는 짝 장치다.
        """
        cached = self._read_bdays_cache()
        if (
            cached is not None
            and cached[0] <= start
            and cached[1] >= end
        ):
            return [d for d in cached[2] if start <= d <= end]

        if cached is not None and cached[0] <= start:
            cstart, fstart, known = cached[0], cached[1] + timedelta(days=1), cached[2]
        else:
            # 앞쪽이 모자람 — 전 범위 재fetch (결과가 옛 목록을 대체)
            cstart = fstart = min(start, cached[0]) if cached else start
            known = []
        fend = max(end, cached[1]) if cached else end
        ref = _KODEX200 if fstart >= _KODEX200_LISTED else _LONG_HISTORY
        ohlcv = self.get_ohlcv([ref], fstart, fend)
        fetched = (
            {pd.Timestamp(t).date() for t in ohlcv["date"]} if len(ohlcv) > 0 else set()
        )
        days = sorted(set(known) | fetched)
        # 아무 것도 확보하지 못했으면 아예 기록하지 않는다 (빈 커버 주장 금지)
        if days:
            self._write_bdays_cache(cstart, max(days), days)
        return [d for d in days if start <= d <= end]

    def _bdays_cache_path(self) -> Path | None:
        if self._cache_dir is None:
            return None
        # v1(`kis_business_days.json`)은 ``end``에 *요청 범위*를 적어 확보하지
        # 못한 구간까지 커버로 주장한다 — 스키마는 같아도 의미가 달라 재사용 불가.
        # 파일명 bump로 옛 파일을 자연 무시(사용자 수동 정리). 재구축 비용은
        # 기준종목 1개 OHLCV 재fetch뿐이라 디렉토리 bump와 달리 사실상 공짜다.
        return self._cache_dir / "kis_business_days_v2.json"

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

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        # KRX 시총규모(.mst 내장) — API 호출 없음 (ADR 0004 2026-05-17 재개정).
        if not tickers:
            return pd.DataFrame(columns=["ticker", "cap_size"])
        by_code = {r.ticker: r.cap_size for r in self._master()}
        rows = [
            {"ticker": t, "cap_size": by_code[t]}
            for t in tickers
            if t in by_code  # 마스터에 없는 ticker는 결과에서 제외
        ]
        return pd.DataFrame(rows, columns=["ticker", "cap_size"])

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        # 업종 코드(.mst 내장 지수업종 분류) — KIS HTTP 호출 0회. 미분류("")·미상 제외.
        if not tickers:
            return pd.DataFrame(columns=["ticker", "industry_code"])
        by_code = {
            r.ticker: r.industry_code
            for r in self._master()
            if r.industry_code  # 미분류("")는 제외
        }
        rows = [
            {"ticker": t, "industry_code": by_code[t]}
            for t in tickers
            if t in by_code
        ]
        return pd.DataFrame(rows, columns=["ticker", "industry_code"])

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        # 상장일자(.mst 내장) — KIS HTTP 호출 0회 (마스터는 1일 캐시).
        if not tickers:
            return pd.DataFrame(columns=["ticker", "listing_date"])
        by_code = {
            r.ticker: r.listing_date
            for r in self._master()
            if r.listing_date is not None
        }
        rows = [
            {"ticker": t, "listing_date": by_code[t]}
            for t in tickers
            if t in by_code  # 마스터에 없거나 파싱 불가 ticker는 제외
        ]
        return pd.DataFrame(rows, columns=["ticker", "listing_date"])

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        # 발행주식수(.mst 내장) — KIS HTTP 호출 0회. get_market_cap Template
        # Method가 시가총액 합성에 쓴다 (ADR 0004 "추가 — 2026-05-22").
        if not tickers:
            return pd.DataFrame(columns=["ticker", "listed_shares"])
        by_code = {
            r.ticker: r.listed_shares
            for r in self._master()
            if r.listed_shares is not None
        }
        rows = [
            {"ticker": t, "listed_shares": by_code[t]}
            for t in tickers
            if t in by_code  # 마스터 부재·발행주식수 파싱 불가 ticker는 제외
        ]
        return pd.DataFrame(rows, columns=["ticker", "listed_shares"])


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


def _normalize_index_ohlcv(
    acc: dict[str, tuple[float, float, float, float, int]],
) -> pd.DataFrame:
    if not acc:
        return pd.DataFrame(columns=_INDEX_COLUMNS)
    rows = []
    for d in sorted(acc):
        o, h, lo, c, v = acc[d]
        rows.append(
            {
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": v,
            }
        )
    return pd.DataFrame(rows, columns=_INDEX_COLUMNS)
