"""DartDisclosureSource — 주요사항보고서(pblntf_ty=B) 조회 (6a, 설계 §3.3).

종목 단축코드 → corp_code(corpCode.xml 매핑) → list.json 조회. KIS(시세)와 별개
외부 소스라 ExecutionContext에 별도 주입(disclosure_source)된다.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from ..errors import DataSourceError
from ..settle import now_kst
from ._corp_master import build_corp_index
from ._list_cache import (
    DartListCache,
    last_settled_rcept_date,
    parse_rcept_dt as _parse_rcept_dt,
)

_LIST_URL = "https://opendart.fss.or.kr/api/list.json"
_DISCLOSURE_COLUMNS = ["ticker", "rcept_dt", "report_nm", "rcept_no"]
_LIST_PAGE_MAX = 100


class DartDisclosureSource:
    """DART 주요사항보고서(pblntf_ty=B) 공시 소스. ``list_fetcher``/``corp_loader``는
    test 주입용(라이브는 기본 HTTP). KIS와 별개라 별도 주입(ADR 0004 — KIS 시세 단독)."""

    def __init__(
        self,
        cache_dir,
        *,
        corp_loader: Callable[[], str] | None = None,
        list_fetcher: Callable[[str, date, date], list[dict]] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._corp_loader = corp_loader
        self._list_fetcher = list_fetcher or self._fetch_list_live
        # 확정 경계 판정용 시계 — 테스트가 결정적으로 재현하도록 주입 가능
        self._now_fn = now_fn or now_kst
        self._list_cache = DartListCache(self._cache_dir / "dart_list_v1")

    def get_disclosures(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        """종목별 [start, end] 주요사항보고서. 컬럼: ticker/rcept_dt/report_nm/rcept_no.

        corp_code 매핑 없는 종목은 제외(``get_ticker_names`` 누락 규약과 동일). rcept_dt는
        YYYYMMDD → date. 접수일이 곧 look-ahead 기준 — 호출 노드가 end=reference_time.
        """
        if not tickers:
            return pd.DataFrame(columns=_DISCLOSURE_COLUMNS)
        corp_map = build_corp_index(self._cache_dir, download=self._corp_loader)
        settled = last_settled_rcept_date(self._now_fn())
        rows: list[dict] = []
        for ticker in tickers:
            corp = corp_map.get(ticker)
            if not corp:
                continue
            for it in self._get_list_cached(corp, start, end, settled):
                rows.append(
                    {
                        "ticker": ticker,
                        "rcept_dt": _parse_rcept_dt(it.get("rcept_dt")),
                        "report_nm": it.get("report_nm"),
                        "rcept_no": it.get("rcept_no"),
                    }
                )
        return pd.DataFrame(rows, columns=_DISCLOSURE_COLUMNS)

    def _get_list_cached(
        self, corp_code: str, start: date, end: date, settled: date
    ) -> list[dict]:
        """확정(접수일 경과) 구간은 디스크 캐시, 미확정 꼬리(오늘~)는 매번 live.

        KIS ``_fetch_timeseries_with_cache``와 동일 절충: 확정 head가 이미 캐시돼
        있으면 head는 캐시에서 읽고 미확정 꼬리만 새로 묻는다 — 미확정 하루
        때문에 전 구간을 다시 내려받는 퇴행 방지. 캐시 miss면 전 구간 1회 fetch
        후 확정분만 영속한다.
        """
        if end <= settled:
            cached = self._list_cache.read(corp_code, start, end)
            if cached is not None:
                return cached
            items = self._list_fetcher(corp_code, start, end)
            self._list_cache.merge(
                corp_code, items, start, end, settled_through=settled
            )
            return items
        if start > settled:
            # 전 구간 미확정 — 캐시 무접촉, 매번 live
            return self._list_fetcher(corp_code, start, end)
        head = self._list_cache.read(corp_code, start, settled)
        if head is not None:
            tail = self._list_fetcher(corp_code, settled + timedelta(days=1), end)
            return [*head, *tail]
        items = self._list_fetcher(corp_code, start, end)
        self._list_cache.merge(
            corp_code, items, start, settled, settled_through=settled
        )
        return items

    def _fetch_list_live(
        self, corp_code: str, start: date, end: date
    ) -> list[dict]:
        key = os.environ.get("DART_API_KEY", "")
        if not key:
            raise DataSourceError(
                source="dart",
                query="list.json",
                cause=RuntimeError("DART_API_KEY 미설정 — backend/.env 확인"),
            )
        items: list[dict] = []
        page = 1
        while True:
            resp = requests.get(
                _LIST_URL,
                params={
                    "crtfc_key": key,
                    "corp_code": corp_code,
                    "bgn_de": start.strftime("%Y%m%d"),
                    "end_de": end.strftime("%Y%m%d"),
                    "pblntf_ty": "B",
                    "page_no": page,
                    "page_count": _LIST_PAGE_MAX,
                },
                timeout=60,
            )
            data = resp.json()
            status = data.get("status")
            if status == "013":  # 조회 결과 없음 — 정상(공시 0건)
                break
            if status != "000":
                raise DataSourceError(
                    source="dart",
                    query=f"list.json(corp={corp_code})",
                    cause=RuntimeError(f"DART status={status} {data.get('message')}"),
                )
            items.extend(data.get("list", []))
            total_page = int(data.get("total_page", 1) or 1)
            if page >= total_page:
                break
            page += 1
        return items
