"""TelegramNotifyOutputNode 테스트.

토큰은 TELEGRAM_BOT_TOKEN 환경변수, chat_id는 노드 파라미터. 메시지는 컬럼
선택 + 고정 포맷. 전송 실패(네트워크/HTTP)는 경고 로깅 후 passthrough, 토큰
미설정은 명시적 에러. HTTP는 httpx.post를 monkeypatch하여 검증.
"""

from __future__ import annotations

import logging

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.notify import (
    TelegramNotifyOutputNode,
    TelegramNotifyParams,
    _format_message,
)


class _FakeResponse:
    """상태 코드만 있는 최소 더블.

    예전에는 ``raise_for_status``를 흉내냈지만, 전송 경로가 그 메서드를 더는
    쓰지 않는다 — 그 예외 메시지에 ``bot<TOKEN>`` URL이 박혀 로그로 샌다
    (아래 ``test_token_never_leaks_into_detail_or_logs``).
    """

    def __init__(self, status_code: int = 200):
        self.status_code = status_code

    def json(self) -> dict:
        return {"ok": self.status_code == 200}

    @property
    def text(self) -> str:
        return ""


def test_format_message_count_and_rows_with_selected_columns():
    df = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자", "score_volume": 87.5},
            {"ticker": "000660", "name": "SK하이닉스", "score_volume": 73.2},
        ]
    )
    msg = _format_message(df, include_columns=["score_volume"], top_n=None)

    assert "발굴 2건" in msg
    assert "삼성전자(005930)" in msg
    assert "SK하이닉스(000660)" in msg
    assert "score_volume=87.5" in msg
    assert "score_volume=73.2" in msg


def test_format_message_top_n_limits_rows_but_count_is_total():
    df = pd.DataFrame(
        [{"ticker": f"{i:06d}", "name": f"N{i}"} for i in range(5)]
    )
    msg = _format_message(df, include_columns=None, top_n=2)

    assert "발굴 5건" in msg  # 총 건수는 전체
    assert "N0(000000)" in msg
    assert "N1(000001)" in msg
    assert "N2(000002)" not in msg  # top_n=2 → 2행만 표시


def test_metadata():
    assert TelegramNotifyOutputNode.type_name == "telegram_notify"
    assert TelegramNotifyOutputNode.category == NodeCategory.OUTPUT
    assert TelegramNotifyOutputNode.display_name


def test_successful_send_calls_httpx_and_passes_through(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN123")
    calls: list[dict] = []

    def fake_post(url, json=None, timeout=None):
        calls.append({"url": url, "json": json, "timeout": timeout})
        return _FakeResponse(200)

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)

    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = TelegramNotifyOutputNode(TelegramNotifyParams(chat_id="-100999"))
    out = node.run([df_in], ExecutionContext())

    assert len(calls) == 1
    assert calls[0]["url"] == "https://api.telegram.org/botTOKEN123/sendMessage"
    assert calls[0]["json"]["chat_id"] == "-100999"
    assert "삼성전자(005930)" in calls[0]["json"]["text"]
    # passthrough — 입력 그대로 반환
    pd.testing.assert_frame_equal(out, df_in)


def test_missing_token_raises_contract_error(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = TelegramNotifyOutputNode(TelegramNotifyParams(chat_id="-100999"))

    with pytest.raises(NodeContractError) as ei:
        node.run([df_in], ExecutionContext())
    assert "TELEGRAM_BOT_TOKEN" in str(ei.value)


def test_send_failure_logs_warning_and_passes_through(monkeypatch, caplog):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN123")

    def boom(url, json=None, timeout=None):
        raise httpx.ConnectError("network down")

    import httpx

    monkeypatch.setattr(httpx, "post", boom)

    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = TelegramNotifyOutputNode(TelegramNotifyParams(chat_id="-100999"))

    import logging

    with caplog.at_level(logging.WARNING):
        out = node.run([df_in], ExecutionContext())  # 예외 없이 통과해야

    pd.testing.assert_frame_equal(out, df_in)
    assert any("텔레그램 전송 실패" in r.message for r in caplog.records)


def test_http_error_status_also_passes_through(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN123")

    def fake_post(url, json=None, timeout=None):
        return _FakeResponse(403)  # raise_for_status → HTTPStatusError

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)

    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = TelegramNotifyOutputNode(TelegramNotifyParams(chat_id="x"))
    out = node.run([df_in], ExecutionContext())  # 예외 없이
    pd.testing.assert_frame_equal(out, df_in)


def test_include_columns_missing_raises(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN123")
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = TelegramNotifyOutputNode(
        TelegramNotifyParams(chat_id="x", include_columns=["score_volume"])
    )
    with pytest.raises(NodeContractError) as ei:
        node.run([df_in], ExecutionContext())
    assert "include_columns" in str(ei.value)


def test_registered_in_library():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    assert TelegramNotifyOutputNode in ALL_LIBRARY_NODES


def test_send_telegram_message_returns_false_without_token(monkeypatch, caplog):
    # 파이프라인 밖(무인 EOD 알림) 재사용 표면 — 토큰 미설정은 조용히
    # 건너뛰되 **로그에는 남긴다**. 절대 raise하지 않는다.
    from swing_trader.nodes.library.notify import send_telegram_message

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    with caplog.at_level(logging.WARNING):
        assert send_telegram_message("chat-1", "hello") is False
    assert "TELEGRAM_BOT_TOKEN" in caplog.text
    assert "chat-1" in caplog.text


def test_send_telegram_message_posts_and_returns_true(monkeypatch):
    from swing_trader.nodes.library import notify as mod

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok-1")
    seen: dict = {}

    class _Resp:
        status_code = 200

    def fake_post(url, json, timeout):
        seen.update(url=url, json=json)
        return _Resp()

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    assert mod.send_telegram_message("chat-1", "hello") is True
    assert seen["json"] == {"chat_id": "chat-1", "text": "hello"}
    assert seen["url"].endswith("/bottok-1/sendMessage")


def test_send_telegram_message_swallows_transport_error(monkeypatch, caplog):
    from swing_trader.nodes.library import notify as mod

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok-1")

    def boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(mod.httpx, "post", boom)
    with caplog.at_level(logging.WARNING):
        assert mod.send_telegram_message("chat-1", "hello") is False
    assert "network down" in caplog.text


# ── [테스트 전송]이 기대는 상세 결과 (이슈 D) ────────────────────────────────
#
# bool 하나로는 "왜 안 갔는지"를 화면에 못 쓴다. 아래 테스트들이 지키는 것은
# 두 가지: (1) 실패 사유가 사람이 읽는 말로 갈린다, (2) **어떤 경로로도 봇
# 토큰이 문자열에 남지 않는다**(로그·응답 공용 규약).

_REAL_TOKEN = "123456:AA-Very_Secret_Token"


class _JsonResponse:
    """실제 httpx.Response에 가까운 테스트 더블 — status_code·json()·text."""

    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def _detailed(monkeypatch, response=None, boom: Exception | None = None):
    from swing_trader.nodes.library import notify as mod

    def fake_post(url, json=None, timeout=None):
        if boom is not None:
            raise boom
        return response

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    return mod


def test_detailed_no_token_is_its_own_reason(monkeypatch):
    from swing_trader.nodes.library.notify import (
        REASON_NO_TOKEN,
        send_telegram_message_detailed,
    )

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    r = send_telegram_message_detailed("123", "hi")
    assert (r.ok, r.reason) == (False, REASON_NO_TOKEN)
    assert "TELEGRAM_BOT_TOKEN" in r.detail


def test_detailed_bad_chat_id_says_what_to_check(monkeypatch):
    from swing_trader.nodes.library.notify import REASON_BAD_CHAT_ID

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    mod = _detailed(
        monkeypatch,
        _JsonResponse(400, {"ok": False, "description": "Bad Request: chat not found"}),
    )
    r = mod.send_telegram_message_detailed("999", "hi")
    assert (r.ok, r.reason) == (False, REASON_BAD_CHAT_ID)
    assert "chat not found" in r.detail
    assert "/start" in r.detail  # 사람이 다음에 할 행동


def test_detailed_invalid_token_and_rate_limit_are_distinguished(monkeypatch):
    from swing_trader.nodes.library.notify import (
        REASON_INVALID_TOKEN,
        REASON_RATE_LIMITED,
    )

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    mod = _detailed(monkeypatch, _JsonResponse(401, {"description": "Unauthorized"}))
    assert mod.send_telegram_message_detailed("1", "hi").reason == REASON_INVALID_TOKEN

    mod = _detailed(monkeypatch, _JsonResponse(429, {"description": "Too Many Requests"}))
    assert mod.send_telegram_message_detailed("1", "hi").reason == REASON_RATE_LIMITED


def test_detailed_network_failure_is_network_not_bad_chat_id(monkeypatch):
    from swing_trader.nodes.library.notify import REASON_NETWORK

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    mod = _detailed(monkeypatch, boom=RuntimeError("connection refused"))
    r = mod.send_telegram_message_detailed("1", "hi")
    assert (r.ok, r.reason) == (False, REASON_NETWORK)
    assert "네트워크" in r.detail


def test_detailed_success(monkeypatch):
    from swing_trader.nodes.library.notify import REASON_SENT

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    mod = _detailed(monkeypatch, _JsonResponse(200, {"ok": True}))
    r = mod.send_telegram_message_detailed("1", "hi")
    assert (r.ok, r.reason) == (True, REASON_SENT)


def test_token_never_leaks_into_detail_or_logs(monkeypatch, caplog):
    """예전 코드의 실제 구멍 — ``raise_for_status()``의 예외 메시지에는 요청 URL이
    통째로 들어가고, 그 URL에는 ``bot<TOKEN>``이 박혀 있다. 그걸 그대로 로깅하면
    봇 토큰이 로그 파일에 평문으로 남았다."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    leaky = RuntimeError(
        f"Client error for url 'https://api.telegram.org/bot{_REAL_TOKEN}/sendMessage'"
    )
    mod = _detailed(monkeypatch, boom=leaky)
    with caplog.at_level(logging.WARNING):
        r = mod.send_telegram_message_detailed("1", "hi")
    assert _REAL_TOKEN not in r.detail
    assert _REAL_TOKEN not in caplog.text
    # 응답 본문 경로도 같은 규약
    mod = _detailed(
        monkeypatch,
        _JsonResponse(500, None, text=f"boom bot{_REAL_TOKEN}/sendMessage"),
    )
    r2 = mod.send_telegram_message_detailed("1", "hi")
    assert _REAL_TOKEN not in r2.detail


def test_bot_token_is_set_reports_presence_only(monkeypatch):
    from swing_trader.nodes.library.notify import bot_token_is_set

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert bot_token_is_set() is False
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "   ")
    assert bot_token_is_set() is False  # 공백만 있는 건 없는 것이다
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", _REAL_TOKEN)
    assert bot_token_is_set() is True
