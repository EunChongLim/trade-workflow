"""알림 문구의 두 가지 계약 — cp949 콘솔에서 죽지 않는다 · 조용히 생략되지 않는다.

## ① cp949

한국어 Windows 콘솔의 기본 코드 페이지는 cp949이고 거기엔 ``—``(em dash)도
``⚠``도 ``✅``도 **없다**. 이 저장소는 그 문자 하나로 기동이 죽은 전력이 있고,
이번 작업 중에도 세 번 겪었다. ``ConsoleHandler``가 최종 방어선이지만, 방어선에
기대는 것과 애초에 못 쓰게 하는 것은 다르다 — 알림 문구는 로그로도 나가므로
**새 모듈의 로그 문자열과 알림 문구를 소스 수준에서** 막는다.

여기서 검사하는 것은 이번 작업이 새로 만든 세 모듈뿐이다. 기존 모듈은
``ConsoleHandler``가 이미 지키고 있고, 지금 와서 전부 고치는 것은 이 작업의
범위가 아니다(고치려면 별건으로 한다).

## ② 조용한 생략

"알림 함수는 있는데 chat_id가 없어 전부 생략"이 오래 잡히지 않은 적이 있다.
알림 4종이 전부 ``send_notification`` 하나를 지나므로, 그 문 하나에 로그를
못 박으면 조용한 생략이 구조적으로 불가능해진다.
"""

from __future__ import annotations

import ast
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from swing_trader.autotrade import daily, fills
from swing_trader.autotrade.daily import (
    Anomaly,
    format_anomalies,
    format_briefing,
    format_close_report,
)
from swing_trader.autotrade.fills import (
    ConfirmedFill,
    FillReconciliation,
    format_fill_report,
)
from swing_trader.settings import SettingsStore

# 이번 작업이 새로 쓴 모듈 — 여기 있는 문구는 처음부터 cp949 안에서 쓴다.
NEW_MODULES = (daily, fills)


def _log_literals(module) -> list[tuple[int, str]]:
    """``_logger.xxx("...")``의 첫 인자 문자열 리터럴 전부 (줄 번호와 함께)."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        target = func.value
        if not (isinstance(target, ast.Name) and target.id == "_logger"):
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            value = node.args[0].value
            if isinstance(value, str):
                out.append((node.lineno, value))
    return out


@pytest.mark.parametrize("module", NEW_MODULES, ids=lambda m: m.__name__)
def test_log_messages_fit_in_a_korean_windows_console(module):
    literals = _log_literals(module)
    assert literals, f"{module.__name__}에 로그가 하나도 없다 (추출이 깨졌다)"
    for lineno, text in literals:
        try:
            text.encode("cp949")
        except UnicodeEncodeError as e:  # pragma: no cover - 실패 시에만
            bad = text[e.start : e.end]
            pytest.fail(
                f"{module.__name__}:{lineno} 로그에 cp949에 없는 문자 {bad!r} "
                f"— 한국어 Windows 콘솔에서 터진다: {text!r}"
            )


def _every_notification_text() -> list[str]:
    """알림 4종이 실제로 내보내는 문구 표본 — 전 분기를 한 번씩 태운다."""
    day = date(2026, 5, 20)
    account_ok = {
        "status": "ok", "cash": 9_500_000.0, "total_value": 10_120_000.0,
        "pnl_today": 120_000.0, "pnl_today_pct": 0.012,
        "baseline_date": "2026-05-19",
    }
    account_err = {"status": "error", "error": "계좌 조회 실패 - 타임아웃"}
    plan = [{"side": "buy", "ticker": "005930", "ordered_qty": 3,
             "plan_price": 71000.0, "intent_reason": "발굴 선정"}]
    positions = {"status": "ok", "items": [
        {"ticker": "005930", "name": "삼성전자", "qty": 3,
         "pnl": 3000.0, "pnl_pct": 0.014}
    ]}
    executed = [
        {"side": "buy", "ticker": "005930", "ordered_qty": 3, "filled_qty": 3,
         "fill_price": 71500.0, "fill_status": "filled",
         "submit_status": "submitted", "intent_reason": "발굴 선정"},
        {"side": "sell", "ticker": "000660", "ordered_qty": 2,
         "submit_status": "rejected", "intent_reason": "stop_loss"},
        {"side": "buy", "ticker": "035720", "ordered_qty": 1,
         "submit_status": "expired", "intent_reason": ""},
    ]
    fill = ConfirmedFill(day, "005930", "buy", 3, 1, 71500.0, "partial", "stop_loss")
    return [
        format_briefing(day=day, snapshot={"account": account_ok,
                                           "market_gate": {"status": "ok", "open": True,
                                                           "reason": "KOSPI가 20일선 위"},
                                           "positions": positions},
                        plan_rows=plan, stopped_reason=None, has_active_spec=True),
        format_briefing(day=day, snapshot={"account": account_err,
                                           "market_gate": {"status": "error",
                                                           "error": "지수 조회 실패"},
                                           "positions": {"status": "error",
                                                         "error": "잔고 조회 실패"}},
                        plan_rows=[], stopped_reason="KIS 조회 실패",
                        has_active_spec=False),
        format_close_report(day=day, snapshot={"account": account_ok,
                                               "positions": positions},
                            executed_rows=executed),
        format_close_report(day=day, snapshot={"account": account_err,
                                               "positions": {"status": "error",
                                                             "error": "잔고 실패"}},
                            executed_rows=[]),
        format_fill_report(FillReconciliation(day=day, checked=1,
                                              newly_filled=(fill,),
                                              still_open=(fill,))),
        format_fill_report(FillReconciliation(day=day, error="조회 실패")),
        format_anomalies(day, [Anomaly("a", "error", "계좌 조회에 실패했습니다"),
                               Anomaly("b", "warn", "안 붙은 주문 1건")]),
    ]


def test_every_notification_text_fits_in_a_korean_windows_console():
    """폰으로도 가고 로그로도 가는 문구다 — cp949에서 터지면 안 된다."""
    for text in _every_notification_text():
        try:
            text.encode("cp949")
        except UnicodeEncodeError as e:  # pragma: no cover
            pytest.fail(f"알림 문구에 cp949 밖 문자 {text[e.start:e.end]!r}: {text!r}")


def test_notification_text_survives_the_console_handler(tmp_path):
    """방어선도 함께 확인한다 — 삼켜지지도, 터지지도 않는다."""
    from swing_trader.deployment import ConsoleHandler

    class _Cp949Stream:
        encoding = "cp949"

        def __init__(self):
            self.written: list[str] = []

        def write(self, text):
            text.encode(self.encoding)
            self.written.append(text)

        def flush(self):
            pass

    stream = _Cp949Stream()
    handler = ConsoleHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    for text in _every_notification_text():
        handler.emit(
            logging.LogRecord("swing_trader.test", logging.WARNING, __file__, 1,
                              text, (), None)
        )
    assert len(stream.written) == len(_every_notification_text())


# ── 조용한 생략 금지 ────────────────────────────────────────────────────────


def test_a_missing_chat_id_is_loud_in_the_log(tmp_path, monkeypatch, caplog):
    from swing_trader.autotrade.report import send_notification

    monkeypatch.delenv("TELEGRAM_NOTIFY_CHAT_ID", raising=False)
    settings = SettingsStore(tmp_path / "settings.json")

    with caplog.at_level(logging.WARNING, logger="swing_trader.autotrade.report"):
        sent = send_notification(settings, "본문", kind="아침 브리핑")

    assert sent is False
    assert "아침 브리핑 알림 생략" in caplog.text
    assert "autotrade_notify_chat_id" in caplog.text


def test_a_missing_bot_token_is_loud_too(tmp_path, monkeypatch, caplog):
    """chat_id는 있는데 토큰이 없는 경우 — 전송 함수가 자기 자리에서 말한다."""
    from swing_trader.autotrade.report import send_notification

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")

    with caplog.at_level(logging.WARNING):
        sent = send_notification(settings, "본문", kind="마감 보고")

    assert sent is False
    assert "TELEGRAM_BOT_TOKEN" in caplog.text


def test_send_notification_never_raises(tmp_path, monkeypatch):
    """알림 실패가 무인 틱을 깨뜨리는 것은 본말전도다."""
    from swing_trader.autotrade.report import send_notification

    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")
    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("무슨 일이든")),
    )

    assert send_notification(settings, "본문", kind="체결") is False


def test_the_bot_token_never_reaches_a_notification_log(tmp_path, monkeypatch, caplog):
    """``…/bot<TOKEN>/…`` URL이 예외 메시지로 새는 경로를 되살리지 않는다."""
    from swing_trader.autotrade.report import send_notification

    token = "123456:AAHsecretsecretsecret"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")

    def _boom(*a, **k):
        raise RuntimeError(
            f"HTTPStatusError for url https://api.telegram.org/bot{token}/sendMessage"
        )

    monkeypatch.setattr("httpx.post", _boom)
    with caplog.at_level(logging.WARNING):
        send_notification(settings, "본문", kind="이상")

    assert token not in caplog.text
    assert "bot***" in caplog.text or "***" in caplog.text


def test_now_is_injected_not_read_from_the_wall_clock():
    """새 잡은 주입된 시각으로 판정한다 — 벽시계를 따로 보면 어긋난다."""
    import inspect

    for fn in (daily.briefing_tick, daily.close_tick, daily.fill_check_tick):
        params = inspect.signature(fn).parameters
        assert "now" in params, f"{fn.__name__}이 now를 받지 않는다"
        assert params["now"].kind is inspect.Parameter.KEYWORD_ONLY


def test_the_notify_jobs_do_not_touch_the_order_surface(tmp_path, monkeypatch):
    """알림 잡은 **주문을 내지 않는다** — 주문 메서드가 없는 대역으로 돈다."""
    from swing_trader.autotrade.ledger import PaperLedger
    from swing_trader.autotrade.scheduler import AutotradeStore

    class _NoOrderTC:
        def inquire_balance(self):
            return []

        def inquire_cash_balance(self):
            return {"cash": 1.0, "equity": 1.0}

        def recent_fills(self, limit=20):
            return []

        def __getattr__(self, name):
            raise AssertionError(f"알림 잡이 주문 표면을 만졌다: {name}")

    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message",
        lambda *a, **k: True,
    )
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    ledger = PaperLedger(tmp_path / "swing-trader.db")

    class _DS:
        def get_ohlcv(self, tickers, s, e):
            import pandas as pd

            return pd.DataFrame()

        def get_ticker_names(self, tickers):
            import pandas as pd

            return pd.DataFrame()

    now = datetime(2026, 5, 20, 16, 0)
    assert daily.close_tick(settings=settings, ledger=ledger, data_source=_DS(),
                            trade_client=_NoOrderTC(), now=now) == "ran"


# ── "어느 전략이 낸 것인가" — 알림 6종 전부가 이름을 싣는다 ──────────────────


def _sent_text(settings, monkeypatch, body="[아침 브리핑] 2026-08-19\n계좌: 평가 1원"):
    from swing_trader.autotrade.report import send_notification

    captured: list[str] = []
    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message",
        lambda chat_id, text: captured.append(text) or True,
    )
    settings.set("autotrade_notify_chat_id", "123456789")
    assert send_notification(settings, body, kind="아침 브리핑") is True
    return captured[0]


def test_a_notification_says_which_strategy_it_came_from(tmp_path, monkeypatch):
    """폰으로 받았을 때 어느 전략이 낸 주문인지 알아야 한다."""
    from swing_trader.autotrade.scheduler import AutotradeStore

    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec(
        {"nodes": [], "edges": []},
        canvas_key="user/jeonhwang-v1",
        at=datetime(2026, 8, 19, 7, 5, tzinfo=timezone.utc),
    )

    text = _sent_text(settings, monkeypatch)
    lines = text.split("\n")
    # **둘째 줄** — 폰 미리보기에 걸리는 자리다. 첫 줄은 제목이라 건드리지 않는다.
    assert lines[0] == "[아침 브리핑] 2026-08-19"
    assert lines[1] == "전략: user/jeonhwang-v1 (2026-08-19 16:05 활성화 사본)"


def test_a_nameless_active_spec_says_so_instead_of_inventing_a_name(tmp_path, monkeypatch):
    """이 필드가 생기기 전에 활성화된 스펙 — 마이그레이션을 강요하지 않는다."""
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("active_autotrade_spec", {"nodes": [], "edges": []})

    assert "전략: 이름 없음" in _sent_text(settings, monkeypatch)


def test_without_an_active_spec_no_strategy_line_is_added(tmp_path, monkeypatch):
    """활성 스펙이 없으면 본문이 이미 그렇게 말한다 — 줄을 늘리지 않는다."""
    settings = SettingsStore(tmp_path / "settings.json")

    assert "전략:" not in _sent_text(settings, monkeypatch)


def test_the_strategy_line_fits_in_a_korean_windows_console(tmp_path):
    """이 줄도 로그로 나간다 — cp949 밖 문자가 있으면 콘솔이 죽는다."""
    from swing_trader.autotrade.report import active_spec_line
    from swing_trader.autotrade.scheduler import AutotradeStore

    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": []}, canvas_key="user/전황-v1")
    active_spec_line(settings).encode("cp949")

    settings.set("active_autotrade_spec_label", None)
    active_spec_line(settings).encode("cp949")


def test_the_strategy_name_never_decides_what_runs(tmp_path):
    """이름은 라벨이다 — 판정 경로(``get_active_spec``)는 이름을 보지 못한다."""
    from swing_trader.autotrade.scheduler import AutotradeStore

    settings = SettingsStore(tmp_path / "settings.json")
    body = {"nodes": [{"id": "tr", "type": "trade", "params": {}}], "edges": []}
    store = AutotradeStore(settings)
    store.set_active_spec(body, canvas_key="user/전혀-다른-이름")

    assert store.get_active_spec() == body


def test_a_broken_label_does_not_stop_the_notification(tmp_path, monkeypatch):
    """관측 장치가 알림을 깨뜨리는 것은 본말전도다."""
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("active_autotrade_spec", {"nodes": []})
    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.AutotradeStore.get_active_spec_label",
        lambda self: (_ for _ in ()).throw(RuntimeError("설정 파일 손상")),
    )

    assert "[아침 브리핑]" in _sent_text(settings, monkeypatch)
