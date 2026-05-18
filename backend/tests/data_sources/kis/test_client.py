"""KisClient — KIS REST GET 공통(헤더/tr_id, rate-limit, 에러 매핑).

KIS는 HTTP 200이라도 body ``rt_cd != "0"`` 이면 실패. 공식 API라 한도
준수 시 차단되지 않으므로 클라이언트 측 rate-limit으로 속도만 조절한다.
"""

from __future__ import annotations

import pytest
import requests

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


class _SeqGet:
    """순차 응답 — (status, body) 리스트를 차례로 반환. 마지막은 반복."""

    def __init__(self, seq: list[tuple[int, dict]]):
        self._seq = seq
        self.calls = 0

    def __call__(self, url, headers=None, params=None, **kw):
        self.calls += 1
        status, body = self._seq[min(self.calls - 1, len(self._seq) - 1)]

        class _R:
            status_code = status

            def json(_s):
                return body

        return _R()


_EGW = (500, {"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수를 초과하였습니다."})
# 병렬 부하서 관측된 transient 패밀리 (KIS가 명시적으로 재시도 요청 / 세션풀)
_E316 = (500, {"rt_cd": "1", "msg_cd": "EGW00316", "msg1": "조회 처리 중 오류 발생하였습니다. 재 조회 수행 부탁드립니다."})
_SESS = (500, {"rt_cd": "1", "msg_cd": "OPSQ1002", "msg1": "SESSION FULL"})
_OK = (200, {"rt_cd": "0", "output": [{"x": 1}]})


def test_retries_on_egw00201_then_succeeds():
    slept: list[float] = []
    g = _SeqGet([_EGW, _EGW, _OK])
    # max_per_sec=0 → 페이싱 sleep 제거; jitter=0 → backoff 결정적
    c = _client(
        g, sleep=slept.append, backoff_base=0.01, max_per_sec=0,
        jitter=lambda: 0.0,
    )
    out = c.get("/uapi/x", "T", {})
    assert out["output"] == [{"x": 1}]
    assert g.calls == 3  # 2회 재시도 후 성공
    assert slept == [0.01, 0.02]  # 지수 backoff


def test_egw00201_exhausts_retries_then_raises_informative_error():
    slept: list[float] = []
    g = _SeqGet([_EGW])  # 계속 rate limit
    c = _client(
        g, sleep=slept.append, backoff_base=0.01, max_retries=4, max_per_sec=0,
        jitter=lambda: 0.0,
    )
    with pytest.raises(DataSourceError) as e:
        c.get("/uapi/x", "T", {})
    assert g.calls == 5  # 1 + 4 재시도 (무한 아님, 경계)
    assert slept == [0.01, 0.02, 0.04, 0.08]  # 지수 backoff, 경계
    assert "EGW00201" in str(e.value.cause)  # bare HTTP 500 아닌 정보성 원인


def test_non_rate_limit_500_is_not_retried():
    slept: list[float] = []
    g = _SeqGet([(500, {"rt_cd": "1", "msg_cd": "EGW9999", "msg1": "다른오류"})])
    c = _client(g, sleep=slept.append, backoff_base=0.01)
    with pytest.raises(DataSourceError):
        c.get("/uapi/x", "T", {})
    assert g.calls == 1  # 재시도 안 함
    assert slept == []  # backoff 없음


def test_retries_on_egw00316_then_succeeds():
    # KIS "조회 처리 중 오류 ... 재 조회 수행 부탁드립니다" — 명시적 재시도 요청
    g = _SeqGet([_E316, _E316, _OK])
    c = _client(g, sleep=lambda s: None, backoff_base=0.01, max_per_sec=0)
    out = c.get("/uapi/x", "T", {})
    assert out["output"] == [{"x": 1}]
    assert g.calls == 3


def test_retries_on_opsq1002_session_full_then_succeeds():
    # 병렬 부하 특유 — 세션풀 초과, 시간 지나면 해소(재시도 가능)
    g = _SeqGet([_SESS, _OK])
    c = _client(g, sleep=lambda s: None, backoff_base=0.01, max_per_sec=0)
    out = c.get("/uapi/x", "T", {})
    assert out["output"] == [{"x": 1}]
    assert g.calls == 2


def test_backoff_includes_jitter_to_desync_parallel_retries():
    # 병렬 워커가 동시에 재시도하지 않도록 backoff에 jitter 가산.
    # jitter 주입 → 결정적 검증(prod 기본은 random).
    slept: list[float] = []
    g = _SeqGet([_EGW, _EGW, _OK])
    c = _client(
        g, sleep=slept.append, backoff_base=0.01, max_per_sec=0,
        jitter=lambda: 0.1,
    )
    c.get("/uapi/x", "T", {})
    assert slept == pytest.approx([0.11, 0.12])  # backoff(0.01,0.02)+jitter(0.1)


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


# ─────────────────────────────────────────────────────────────────────
# transport(전송) 계층 transient 재시도 (ADR 0004 "추가 — 2026-05-18")
# 단일 ConnectTimeout 등으로 장시간 백테스트가 abort되던 버그.
# ─────────────────────────────────────────────────────────────────────


class _RaiseThenOk:
    """1회차에 주입 예외, 2회차부터 정상 OK 응답."""

    def __init__(self, exc: Exception):
        self._exc = exc
        self.calls = 0

    def __call__(self, url, headers=None, params=None, **kw):
        self.calls += 1
        if self.calls == 1:
            raise self._exc

        class _R:
            status_code = 200

            def json(_s):
                return {"rt_cd": "0", "output": [{"x": 1}]}

        return _R()


def test_retries_on_connect_timeout_then_succeeds():
    slept: list[float] = []
    g = _RaiseThenOk(requests.exceptions.ConnectTimeout("connect timed out"))
    c = _client(
        g, sleep=slept.append, backoff_base=0.01, max_per_sec=0,
        jitter=lambda: 0.0,
    )
    out = c.get("/uapi/x", "T", {})
    assert out["output"] == [{"x": 1}]
    assert g.calls == 2          # 1회 재시도 후 성공
    assert slept == [0.01]       # transport도 JSON-transient와 동일 backoff


class _AlwaysRaise:
    def __init__(self, exc: Exception):
        self._exc = exc
        self.calls = 0

    def __call__(self, url, headers=None, params=None, **kw):
        self.calls += 1
        raise self._exc


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.SSLError("cert verify failed"),  # 영구 TLS
        requests.exceptions.InvalidURL("bad url"),           # 설정 오류
        requests.exceptions.MissingSchema("no scheme"),      # 설정 오류
    ],
)
def test_non_transient_transport_is_not_retried(exc):
    slept: list[float] = []
    g = _AlwaysRaise(exc)
    c = _client(g, sleep=slept.append, backoff_base=0.01, max_per_sec=0)
    with pytest.raises(DataSourceError):
        c.get("/uapi/x", "T", {})
    assert g.calls == 1   # 즉시 raise (설정·실에러 은폐 금지)
    assert slept == []    # backoff 없음


def test_transport_transient_exhausts_unified_budget_then_raises_with_cause():
    slept: list[float] = []
    err = requests.exceptions.ConnectTimeout("connect timed out")
    g = _AlwaysRaise(err)
    c = _client(
        g, sleep=slept.append, backoff_base=0.01, max_retries=3,
        max_per_sec=0, jitter=lambda: 0.0,
    )
    with pytest.raises(DataSourceError) as e:
        c.get("/uapi/x", "T", {})
    assert g.calls == 4                       # 1 + max_retries(3) — 통합 예산
    assert slept == [0.01, 0.02, 0.04]        # JSON-transient와 동일 backoff
    assert e.value.cause is err               # 원 transport 예외 보존


def test_transport_retry_is_cancel_aware_single_channel():
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    g = _AlwaysRaise(requests.exceptions.ConnectTimeout("timed out"))
    c = _client(g, sleep=lambda _s: None, backoff_base=0.01, max_per_sec=0)
    ev = threading.Event()
    ev.set()  # 시작부터 취소 — backoff 전 raise_if_cancelled가 즉시 잡아야
    prev = set_sink("n", lambda _e: None, cancel_event=ev)
    try:
        with pytest.raises(PipelineCancelledError):
            c.get("/uapi/x", "T", {})
    finally:
        restore_sink(prev)
    assert g.calls == 1   # 1회 실패 → backoff 전 취소 → 무한 재시도 안 함
