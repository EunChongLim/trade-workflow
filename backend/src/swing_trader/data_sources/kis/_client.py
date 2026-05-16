"""KIS REST 공통 클라이언트 — 헤더/tr_id, rate-limit, 에러 매핑 (ADR 0004).

KIS는 공식 인증 API라 한도만 준수하면 anti-scraping 차단이 없다(pykrx
폐기 이유). 클라이언트 측 min-interval 페이싱으로 KIS 한도(실전 ~20/s)를
지키며 전체시장 스캔이 완주하도록 한다. HTTP 200이라도 ``rt_cd != "0"``
이면 실패로 간주해 ``DataSourceError``로 통일.

전체시장(~924) per-ticker 스캔은 페이싱에도 KIS ``EGW00201``("초당
거래건수 초과", HTTP 500 + JSON body)에 걸릴 수 있다 — 이때만 지수
backoff로 제한 재시도(투자자/OHLCV는 parquet 캐시되어 콜드 1회만 느림).
backoff 직전 ``raise_if_cancelled``로 협력적 중지 단일 채널을 유지한다.
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from typing import Any

import requests

from .._http import install_default_timeout
from ..errors import DataSourceError
from ._token import KisTokenManager

# KIS transient 에러 패밀리 — backoff 재시도 대상 (전부 HTTP 500 + JSON body).
# EGW00201 "초당 거래건수 초과"(페이싱에도 발생), EGW00316 "조회 처리 중 오류
# … 재 조회 수행 부탁드립니다"(KIS가 명시적으로 재시도 요청), OPSQ1002
# "SESSION FULL"(병렬 부하 시 세션풀 초과, 시간 지나면 해소). 그 외 msg_cd·
# rt_cd!=0은 실에러로 즉시 raise(은폐 금지).
_RETRYABLE_MSG_CDS = frozenset({"EGW00201", "EGW00316", "OPSQ1002"})


def _safe_json(resp: Any) -> dict[str, Any] | None:
    try:
        return resp.json()
    except Exception:
        return None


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
        max_retries: int = 5,
        backoff_base: float = 0.5,
        backoff_cap: float = 8.0,
        jitter: Callable[[], float] | None = None,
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
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        # 병렬 워커가 동시에 재시도해 다시 충돌(thundering herd)하지 않도록
        # backoff에 jitter 가산. 기본은 [0, base) 균등난수(테스트는 주입).
        self._jitter = (
            jitter if jitter is not None
            else (lambda: random.uniform(0.0, backoff_base))
        )
        self._lock = threading.Lock()
        self._last_at: float | None = None

    def _backoff(self, attempt: int) -> float:
        capped = min(self._backoff_base * (2 ** (attempt - 1)), self._backoff_cap)
        return capped + self._jitter()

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
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._tm.token()}",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }
        attempt = 0
        while True:
            self._pace()
            try:
                resp = self._get(
                    f"{self._base_url}{path}", headers=headers, params=params
                )
                status = resp.status_code
                body = _safe_json(resp)
            except Exception as e:
                raise DataSourceError(source="kis", query=query, cause=e) from e

            retryable = (
                body is not None
                and str(body.get("msg_cd", "")) in _RETRYABLE_MSG_CDS
            )
            if retryable and attempt < self._max_retries:
                attempt += 1
                # 협력적 중지 단일 채널 — 긴 backoff 중에도 중지 반응 유지
                from ...nodes.progress import raise_if_cancelled

                raise_if_cancelled()
                self._sleep(self._backoff(attempt))
                continue

            if status != 200:
                cause = (
                    RuntimeError(
                        f"{body.get('msg_cd', '')} {body.get('msg1', '')}".strip()
                    )
                    if body is not None and body.get("msg_cd")
                    else RuntimeError(f"HTTP {status}")
                )
                raise DataSourceError(source="kis", query=query, cause=cause)
            if body is None:
                raise DataSourceError(
                    source="kis",
                    query=query,
                    cause=RuntimeError("non-JSON 200 response"),
                )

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
