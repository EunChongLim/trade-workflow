"""KIS 접근토큰 관리 — 발급/영속/재사용 (ADR 0004).

KIS 원칙: access_token은 24h 유효, 6h 이내 재호출 시 동일 토큰 반환,
1일 1회 발급 원칙. 매 실행 재발급하면 KIS가 차단하므로 ``.cache/``에
영속하고 유효한 동안(메모리+디스크) 재사용한다. 스레드 안전.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

import requests

from ..errors import DataSourceError

_QUERY = "oauth2/tokenP"


class KisTokenManager:
    def __init__(
        self,
        app_key: str,
        app_secret: str,
        *,
        base_url: str,
        cache_path: Path,
        refresh_margin_s: float = 600.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._app_key = app_key
        self._app_secret = app_secret
        self._base_url = base_url.rstrip("/")
        self._cache_path = Path(cache_path)
        self._margin = refresh_margin_s
        self._clock = clock
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires_at: float = 0.0

    def token(self) -> str:
        with self._lock:
            if self._valid(self._token, self._expires_at):
                return self._token  # type: ignore[return-value]
            cached = self._read_cache()
            if cached is not None and self._valid(cached[0], cached[1]):
                self._token, self._expires_at = cached
                return self._token
            return self._issue()

    def _valid(self, token: str | None, expires_at: float) -> bool:
        return token is not None and expires_at - self._clock() > self._margin

    def _read_cache(self) -> tuple[str, float] | None:
        if not self._cache_path.exists():
            return None
        try:
            raw = json.loads(self._cache_path.read_text())
            # 토큰은 발급한 앱키에 묶여 있다 — 키 핫리로드(설정 모달) 뒤 다른
            # 키의 캐시를 재사용하면 새 appkey 헤더 + 옛 토큰 조합으로 전 콜이
            # 거부된다. app_key 미기록(구 포맷) 캐시도 소유 불명이라 버린다.
            if raw.get("app_key") != self._app_key:
                return None
            return str(raw["access_token"]), float(raw["expires_at"])
        except (ValueError, KeyError, OSError):
            return None

    def _issue(self) -> str:
        try:
            resp = requests.post(
                f"{self._base_url}/oauth2/tokenP",
                json={
                    "grant_type": "client_credentials",
                    "appkey": self._app_key,
                    "appsecret": self._app_secret,
                },
            )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            body = resp.json()
            access = body["access_token"]
            expires_in = float(body.get("expires_in", 86400))
        except Exception as e:
            raise DataSourceError(source="kis", query=_QUERY, cause=e) from e

        self._token = str(access)
        self._expires_at = self._clock() + expires_in
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache_path.write_text(
            json.dumps(
                {
                    "access_token": self._token,
                    "expires_at": self._expires_at,
                    "app_key": self._app_key,
                }
            )
        )
        return self._token
