"""KisClient 동시 in-flight 캡 (ADR 0004 "추가 — 동시 in-flight 캡").

OPSQ1002(SESSION FULL)는 동시 세션 초과다. 클라이언트가 동시 in-flight
KIS 요청을 최대 K로 제한해야 한다. 행위는 공개 인터페이스(``get`` /
``set_limit``)로만 검증 — 내부 gate 구조는 리팩터 디테일.
"""

from __future__ import annotations

import threading

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis._client import KisClient


class _Tok:
    def token(self) -> str:
        return "BEAR"


class _ConcurrencyProbe:
    """http_get fake — 동시 진입 피크를 기록하고 테스트가 풀 때까지 블록."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.active = 0
        self.peak = 0
        self.entered = 0
        self._release = threading.Event()

    def __call__(self, url, headers=None, params=None, **kw):
        with self._cond:
            self.active += 1
            self.entered += 1
            self.peak = max(self.peak, self.active)
            self._cond.notify_all()
        self._release.wait()
        with self._cond:
            self.active -= 1
            self._cond.notify_all()

        class _R:
            status_code = 200

            def json(_s):
                return {"rt_cd": "0", "output": []}

        return _R()

    def wait_active(self, n: int, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: self.active >= n, timeout=timeout)

    def wait_entered(self, n: int, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(
                lambda: self.entered >= n, timeout=timeout
            )

    def free_all(self) -> None:
        self._release.set()


def _client(get, **kw):
    return KisClient(
        _Tok(),
        base_url="https://openapi.koreainvestment.com:9443",
        app_key="AK",
        app_secret="AS",
        http_get=get,
        max_per_sec=0,  # 페이싱 제거 — gate만 동시성 지배
        **kw,
    )


def test_get_never_exceeds_max_inflight_under_concurrency():
    probe = _ConcurrencyProbe()
    c = _client(probe, max_inflight=2)
    threads = [
        threading.Thread(target=lambda: c.get("/x", "T", {})) for _ in range(5)
    ]
    for t in threads:
        t.start()
    try:
        # gate는 정확히 K=2만 http_get에 진입시키고 나머지 3은 gate에서 대기.
        assert probe.wait_active(2, timeout=2.0)
        # settle 대기 (WHY non-obvious): 캡이 깨진 구현은 5개가 즉시 전부
        # 진입해 peak=5가 된다 — 단언과 레이스하지 않도록 overshoot를
        # 관측할 bounded 창을 준다. 정상이면 entered>=3은 타임아웃.
        assert not probe.wait_entered(3, timeout=0.2)
        assert probe.peak == 2
    finally:
        probe.free_all()
        for t in threads:
            t.join(timeout=2.0)
    assert all(not t.is_alive() for t in threads)
    assert probe.entered == 5
    assert probe.peak == 2


def test_set_limit_raises_cap_live_and_wakes_waiters():
    probe = _ConcurrencyProbe()
    c = _client(probe, max_inflight=1)
    threads = [
        threading.Thread(target=lambda: c.get("/x", "T", {})) for _ in range(3)
    ]
    for t in threads:
        t.start()
    try:
        # 한도 1 — 1개만 진입, 2개는 gate 대기.
        assert probe.wait_active(1, timeout=2.0)
        assert not probe.wait_entered(2, timeout=0.2)
        assert probe.peak == 1
        # 라이브 상향 → 대기 워커가 깨어 즉시 추가 진입(이후 획득부터 적용).
        c.set_limit(3)
        assert probe.wait_active(3, timeout=2.0)
        assert probe.peak == 3
    finally:
        probe.free_all()
        for t in threads:
            t.join(timeout=2.0)
    assert all(not t.is_alive() for t in threads)
    assert probe.entered == 3
    assert probe.peak == 3


def test_acquire_is_cancel_aware_via_single_channel():
    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    probe = _ConcurrencyProbe()
    c = _client(probe, max_inflight=1)
    occ = threading.Thread(target=lambda: c.get("/x", "T", {}))
    occ.start()
    try:
        assert probe.wait_active(1, timeout=2.0)  # 유일 슬롯 점유

        ev = threading.Event()
        captured: list[BaseException] = []

        def waiter() -> None:
            prev = set_sink("n", lambda _e: None, cancel_event=ev)
            try:
                c.get("/y", "T", {})
            except BaseException as e:  # noqa: BLE001 — 단언용 캡처
                captured.append(e)
            finally:
                restore_sink(prev)

        w = threading.Thread(target=waiter)
        w.start()
        ev.set()  # gate 대기 중 협력적 중지 트리거
        w.join(timeout=2.0)
        assert not w.is_alive()  # 무한 블록 아님
        assert captured and isinstance(captured[0], PipelineCancelledError)
    finally:
        probe.free_all()
        occ.join(timeout=2.0)
    assert not occ.is_alive()


class _Raise:
    def __call__(self, *a, **kw):
        raise RuntimeError("network down")


class _Status:
    def __init__(self, status, body):
        self._status, self._body = status, body

    def __call__(self, *a, **kw):
        body, status = self._body, self._status

        class _R:
            status_code = status

            def json(_s):
                return body

        return _R()


def _ok_within(c, timeout: float) -> bool:
    """슬롯 누수 시 acquire가 영구 블록 — 스레드+join으로 유한 검증."""
    done: list[bool] = []
    t = threading.Thread(
        target=lambda: (c.get("/z", "T", {}), done.append(True))
    )
    t.start()
    t.join(timeout=timeout)
    return bool(done)


@pytest.mark.parametrize(
    "fake",
    [
        _Raise(),  # HTTP 예외 경로
        _Status(500, {"rt_cd": "1", "msg_cd": "EGW9999", "msg1": "x"}),  # 비-200 비재시도
        _Status(500, {"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "rate"}),  # 재시도 소진
    ],
)
def test_slot_released_on_every_failure_path(fake):
    c = _client(
        fake, max_inflight=1, sleep=lambda _s: None, max_retries=2,
        backoff_base=0.0, jitter=lambda: 0.0,
    )
    # 한도(1)보다 많은 연속 실패 — 슬롯 누수면 다음 acquire가 영구 블록.
    for _ in range(3):
        with pytest.raises(DataSourceError):
            c.get("/x", "T", {})
    # 실패 후에도 슬롯이 회복돼 정상 호출이 유한 시간에 완료돼야 함.
    c._get = _Status(200, {"rt_cd": "0", "output": []})
    assert _ok_within(c, timeout=2.0)


@pytest.mark.parametrize("bad", [0, -1, 2.5, "2", True, None])
def test_constructor_rejects_invalid_max_inflight(bad):
    with pytest.raises(ValueError):
        _client(_Status(200, {"rt_cd": "0", "output": []}), max_inflight=bad)


@pytest.mark.parametrize("bad", [0, -3, 1.0, "1", False, None])
def test_set_limit_rejects_invalid_and_keeps_previous(bad):
    probe = _ConcurrencyProbe()
    c = _client(probe, max_inflight=2)
    with pytest.raises(ValueError):
        c.set_limit(bad)
    # 거부 후 이전 한도(2) 유지 — 부분 손상 없음.
    threads = [
        threading.Thread(target=lambda: c.get("/x", "T", {})) for _ in range(4)
    ]
    for t in threads:
        t.start()
    try:
        assert probe.wait_active(2, timeout=2.0)
        assert not probe.wait_entered(3, timeout=0.2)
        assert probe.peak == 2
    finally:
        probe.free_all()
        for t in threads:
            t.join(timeout=2.0)
    assert probe.peak == 2
