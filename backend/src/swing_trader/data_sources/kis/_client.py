"""KIS REST 공통 클라이언트 — 헤더/tr_id, rate-limit, 에러 매핑 (ADR 0004).

KIS는 공식 인증 API라 한도만 준수하면 anti-scraping 차단이 없다(pykrx
폐기 이유). 클라이언트 측 min-interval 페이싱으로 KIS 한도(실전 ~20/s)를
지키며 전체시장 스캔이 완주하도록 한다. HTTP 200이라도 ``rt_cd != "0"``
이면 실패로 간주해 ``DataSourceError``로 통일.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import requests

from .._http import install_default_timeout
from ..errors import DataSourceError
from ._token import KisTokenManager


class KisClient:
    def __init__(
        self,
        token_manager: KisTokenManager,
        *,
        base_url: str,
        app_key: str,
        app_secret: str,
        http_get: Callable[..., Any] | None = None,
        max_per_sec: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        install_default_timeout()  # KIS도 requests — 행 시 10s 타임아웃
        self._tm = token_manager
        self._base_url = base_url.rstrip("/")
        self._app_key = app_key
        self._app_secret = app_secret
        self._get = http_get if http_get is not None else requests.get
        self._min_interval = 1.0 / max_per_sec if max_per_sec > 0 else 0.0
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_at: float | None = None

    def _pace(self) -> None:
        with self._lock:
            if self._last_at is not None:
                wait = self._min_interval - (self._clock() - self._last_at)
                if wait > 0:
                    self._sleep(wait)
            self._last_at = self._clock()

    def get(
        self, path: str, tr_id: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        query = f"{path} {tr_id}"
        self._pace()
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._tm.token()}",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }
        try:
            resp = self._get(
                f"{self._base_url}{path}", headers=headers, params=params
            )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            body = resp.json()
        except Exception as e:
            raise DataSourceError(source="kis", query=query, cause=e) from e

        rt_cd = body.get("rt_cd")
        if rt_cd is not None and str(rt_cd) != "0":
            raise DataSourceError(
                source="kis",
                query=query,
                cause=RuntimeError(
                    f"{body.get('msg_cd', '')} {body.get('msg1', '')}".strip()
                ),
            )
        return body
