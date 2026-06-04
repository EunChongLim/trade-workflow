"""DartDisclosureSource — 주요사항보고서(pblntf_ty=B) 조회 (6a, 설계 §3.3).

종목 단축코드 → corp_code(corpCode.xml 매핑) → list.json 조회. KIS(시세)와 별개
외부 소스라 ExecutionContext에 별도 주입(disclosure_source)된다.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from ..errors import DataSourceError
from ._corp_master import build_corp_index

_LIST_URL = "https://opendart.fss.or.kr/api/list.json"
_DISCLOSURE_COLUMNS = ["ticker", "rcept_dt", "report_nm", "rcept_no"]
_LIST_PAGE_MAX = 100


def _parse_rcept_dt(s: str | None) -> date | None:
    s = (s or "").strip()
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


class DartDisclosureSource:
    """DART 주요사항보고서(pblntf_ty=B) 공시 소스. ``list_fetcher``/``corp_loader``는
    test 주입용(라이브는 기본 HTTP). KIS와 별개라 별도 주입(ADR 0004 — KIS 시세 단독)."""

    def __init__(
        self,
        cache_dir,
        *,
        corp_loader: Callable[[], str] | None = None,
        list_fetcher: Callable[[str, date, date], list[dict]] | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._corp_loader = corp_loader
        self._list_fetcher = list_fetcher or self._fetch_list_live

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
        rows: list[dict] = []
        for ticker in tickers:
            corp = corp_map.get(ticker)
            if not corp:
                continue
            for it in self._list_fetcher(corp, start, end):
                rows.append(
                    {
                        "ticker": ticker,
                        "rcept_dt": _parse_rcept_dt(it.get("rcept_dt")),
                        "report_nm": it.get("report_nm"),
                        "rcept_no": it.get("rcept_no"),
                    }
                )
        return pd.DataFrame(rows, columns=_DISCLOSURE_COLUMNS)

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
