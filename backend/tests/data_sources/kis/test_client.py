"""KisClient — KIS REST GET 공통(헤더/tr_id, rate-limit, 에러 매핑).

KIS는 HTTP 200이라도 body ``rt_cd != "0"`` 이면 실패. 공식 API라 한도
준수 시 차단되지 않으므로 클라이언트 측 rate-limit으로 속도만 조절한다.
"""

from __future__ import annotations

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis._client import KisClient


class _Tok:
    def token(self) -> str:
        return "BEAR"


class _FakeGet:
    def __init__(self, body=None, status=200):
        self.calls: list[dict] = []
        self.body = body if body is not None else {"rt_cd": "0", "output": []}
        self.status = status

    def __call__(self, url, headers=None, params=None, **kw):
        self.calls.append({"url": url, "headers": headers, "params": params})

        class _R:
            status_code = self.status

            def json(_s):
                return self.body

        return _R()


def _client(get, **kw):
    return KisClient(
        _Tok(),
        base_url="https://openapi.koreainvestment.com:9443",
        app_key="AK",
        app_secret="AS",
        http_get=get,
        **kw,
    )


def test_get_builds_headers_and_returns_body(monkeypatch):
    fake = _FakeGet({"rt_cd": "0", "output": [{"x": 1}]})
    c = _client(fake)
    out = c.get("/uapi/x", "TRID1", {"FID": "J"})
    assert out["output"] == [{"x": 1}]
    h = fake.calls[0]["headers"]
    assert h["authorization"] == "Bearer BEAR"
    assert h["appkey"] == "AK" and h["appsecret"] == "AS"
    assert h["tr_id"] == "TRID1" and h["custtype"] == "P"
    assert fake.calls[0]["url"].endswith("/uapi/x")
    assert fake.calls[0]["params"] == {"FID": "J"}


def test_non_200_raises_datasource_error():
    c = _client(_FakeGet(status=500))
    with pytest.raises(DataSourceError) as e:
        c.get("/uapi/x", "T", {})
    assert e.value.source == "kis" and "T" in e.value.query


def test_rt_cd_failure_raises_datasource_error():
    c = _client(_FakeGet({"rt_cd": "1", "msg1": "초과", "msg_cd": "E"}))
    with pytest.raises(DataSourceError) as e:
        c.get("/uapi/x", "T", {})
    assert e.value.source == "kis"
    assert "초과" in str(e.value.cause)


def test_rate_limit_paces_calls():
    """min-interval 페이싱 — 결정적 검증(주입 clock/sleep)."""
    fake = _FakeGet()
    t = {"v": 0.0}
    slept: list[float] = []

    def fake_sleep(s: float) -> None:
        slept.append(s)
        t["v"] += s

    c = _client(
        fake, max_per_sec=5.0, clock=lambda: t["v"], sleep=fake_sleep
    )  # 최소 간격 0.2s
    c.get("/a", "T", {})       # 첫 호출 즉시
    t["v"] = 0.05              # 0.05s 경과
    c.get("/a", "T", {})       # 0.15s 더 기다려야
    assert slept and abs(slept[-1] - 0.15) < 1e-9
