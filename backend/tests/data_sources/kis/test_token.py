"""KisTokenManager — 접근토큰 발급/영속/재사용.

KIS는 1일 1회 발급·6h 재사용·24h 유효 원칙이라 토큰을 .cache에 영속하고
유효한 동안 재사용해야 한다(매 실행 재발급 시 KIS가 차단).
"""

from __future__ import annotations

import json

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis._token import KisTokenManager


class _FakePost:
    def __init__(self, token="tok-1", expires_in=86400, status=200):
        self.calls: list[dict] = []
        self.token = token
        self.expires_in = expires_in
        self.status = status

    def __call__(self, url, json=None, **kw):
        self.calls.append({"url": url, "json": json})

        class _R:
            status_code = self.status

            def json(_self):
                return {
                    "access_token": self.token,
                    "token_type": "Bearer",
                    "expires_in": self.expires_in,
                }

        return _R()


def _mgr(tmp_path, clock):
    return KisTokenManager(
        "APPKEY",
        "APPSECRET",
        base_url="https://openapi.koreainvestment.com:9443",
        cache_path=tmp_path / "kis_token.json",
        clock=clock,
    )


def test_issues_token_once_then_reuses_in_memory(tmp_path, monkeypatch):
    fake = _FakePost()
    monkeypatch.setattr("swing_trader.data_sources.kis._token.requests.post", fake)
    t = {"v": 1000.0}
    mgr = _mgr(tmp_path, lambda: t["v"])

    assert mgr.token() == "tok-1"
    assert mgr.token() == "tok-1"  # 유효 → 재사용
    assert len(fake.calls) == 1
    # tokenP로 POST, body에 grant_type/appkey/appsecret
    body = fake.calls[0]["json"]
    assert fake.calls[0]["url"].endswith("/oauth2/tokenP")
    assert body["grant_type"] == "client_credentials"
    assert body["appkey"] == "APPKEY" and body["appsecret"] == "APPSECRET"
    # 캐시 파일 영속
    saved = json.loads((tmp_path / "kis_token.json").read_text())
    assert saved["access_token"] == "tok-1"


def test_persisted_token_reused_by_fresh_manager_no_issue(tmp_path, monkeypatch):
    fake = _FakePost()
    monkeypatch.setattr("swing_trader.data_sources.kis._token.requests.post", fake)
    t = {"v": 1000.0}
    _mgr(tmp_path, lambda: t["v"]).token()
    assert len(fake.calls) == 1

    # 새 매니저(=재시작)도 유효 캐시면 재발급 안 함
    fresh = _mgr(tmp_path, lambda: t["v"] + 100)
    assert fresh.token() == "tok-1"
    assert len(fake.calls) == 1


def test_expired_cache_triggers_reissue(tmp_path, monkeypatch):
    fake = _FakePost(token="tok-1", expires_in=86400)
    monkeypatch.setattr("swing_trader.data_sources.kis._token.requests.post", fake)
    t = {"v": 1000.0}
    mgr = _mgr(tmp_path, lambda: t["v"])
    assert mgr.token() == "tok-1"

    fake.token = "tok-2"
    t["v"] = 1000.0 + 86400  # 만료 시점 경과
    assert mgr.token() == "tok-2"
    assert len(fake.calls) == 2


def test_cache_not_reused_when_app_key_changed(tmp_path, monkeypatch):
    """키 교체(핫리로드) 후 옛 키로 발급된 캐시 토큰을 재사용하지 않는다.

    토큰은 발급한 앱키에 묶여 있다 — 새 키 + 옛 토큰 헤더 조합은 KIS가
    거부한다. 캐시에 app_key를 함께 적어 다른 키의 캐시는 무시하고 재발급.
    """
    fake = _FakePost(token="tok-old")
    monkeypatch.setattr("swing_trader.data_sources.kis._token.requests.post", fake)
    t = {"v": 1000.0}
    _mgr(tmp_path, lambda: t["v"]).token()
    assert len(fake.calls) == 1

    fake.token = "tok-new"
    changed = KisTokenManager(
        "NEWKEY",
        "NEWSECRET",
        base_url="https://openapi.koreainvestment.com:9443",
        cache_path=tmp_path / "kis_token.json",
        clock=lambda: t["v"],
    )
    assert changed.token() == "tok-new"  # 옛 캐시 무시 → 재발급
    assert len(fake.calls) == 2
    # 같은 새 키의 다음 매니저는 그 캐시를 재사용한다 (1일 1회 발급 원칙 유지)
    again = KisTokenManager(
        "NEWKEY",
        "NEWSECRET",
        base_url="https://openapi.koreainvestment.com:9443",
        cache_path=tmp_path / "kis_token.json",
        clock=lambda: t["v"],
    )
    assert again.token() == "tok-new"
    assert len(fake.calls) == 2


def test_http_error_wrapped_as_datasource_error(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "swing_trader.data_sources.kis._token.requests.post",
        _FakePost(status=500),
    )
    with pytest.raises(DataSourceError) as e:
        _mgr(tmp_path, lambda: 0.0).token()
    assert e.value.source == "kis"
    assert "tokenP" in e.value.query
