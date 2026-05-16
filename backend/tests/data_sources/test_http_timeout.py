"""KRX HTTP 기본 타임아웃 주입 — pykrx/FinanceDataReader는 requests를
timeout 없이 호출해, KRX가 느리거나 행이면 워커 스레드가 영구 블로킹되고
협력적 취소(report_progress 사이 체크)가 그 시간만큼 안 먹는다. 따라서
``requests.Session.request``에 기본 timeout을 1회 주입한다."""

from __future__ import annotations

import requests

from swing_trader.data_sources._http import install_default_timeout


def _capture_timeout(monkeypatch) -> dict:
    seen: dict = {}

    def fake_send(self, request, **kw):
        seen["timeout"] = kw.get("timeout")
        resp = requests.models.Response()
        resp.status_code = 200
        resp._content = b"{}"
        return resp

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fake_send)
    return seen


def test_install_injects_default_timeout(monkeypatch):
    orig = requests.sessions.Session.request
    try:
        seen = _capture_timeout(monkeypatch)
        install_default_timeout(10.0)
        requests.Session().get("http://example.invalid/")
        assert seen["timeout"] == 10.0
    finally:
        requests.sessions.Session.request = orig


def test_caller_timeout_preserved(monkeypatch):
    orig = requests.sessions.Session.request
    try:
        seen = _capture_timeout(monkeypatch)
        install_default_timeout(10.0)
        requests.Session().get("http://example.invalid/", timeout=3)
        assert seen["timeout"] == 3
    finally:
        requests.sessions.Session.request = orig


def test_idempotent_first_value_wins(monkeypatch):
    orig = requests.sessions.Session.request
    try:
        seen = _capture_timeout(monkeypatch)
        install_default_timeout(10.0)
        install_default_timeout(99.0)  # 두 번째 호출은 무시 (이중 wrap 방지)
        requests.Session().get("http://example.invalid/")
        assert seen["timeout"] == 10.0
    finally:
        requests.sessions.Session.request = orig
