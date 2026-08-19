"""체결 확인 — 원장이 "접수"까지만 알던 자리를 KIS 진실로 메운다 (S1 #2).

여기서 못 박는 계약 셋:
  1. 확인할 것이 없으면 **KIS를 부르지 않는다** (호출 예산의 실체).
  2. 조회 실패를 "미체결"로 적지 않는다 (모름 != 없음).
  3. 접수 수량과 체결 수량을 **다른 열**에 둔다 (부분체결이 사라지지 않는다).

결정적: 주입 now · 실제 PaperLedger(tmp) · fake trade client. KIS 호출 0.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from swing_trader.autotrade.fills import (
    FillReconciliation,
    format_fill_report,
    reason_label,
    reconcile_fills,
)
from swing_trader.autotrade.ledger import (
    FILL_FILLED,
    FILL_PARTIAL,
    FILL_UNFILLED,
    PaperLedger,
)

_D = date(2026, 5, 19)
_D1 = date(2026, 5, 20)
_NOW = datetime(2026, 5, 20, 9, 6)


class _TC:
    """당일 체결 조회 대역 — 호출 횟수를 센다(예산 검증의 계측기)."""

    def __init__(self, fills=(), raises=False):
        self._fills = [dict(f) for f in fills]
        self._raises = raises
        self.calls = 0

    def recent_fills(self, limit=20):
        self.calls += 1
        if self._raises:
            raise RuntimeError("KIS 체결 조회 타임아웃")
        return list(self._fills)


class _ExplodingTC:
    """만지면 터진다 — "묻지 않았다"를 증명하는 대역."""

    def recent_fills(self, limit=20):
        raise AssertionError("확인할 것이 없는데 KIS를 불렀다")


@pytest.fixture()
def ledger(tmp_path):
    return PaperLedger(tmp_path / "swing-trader.db")


def _submitted(ledger, ticker="005930", qty=3, side="buy", reason="발굴 선정"):
    ledger.record_pending_intent(_D, ticker, side, qty, reason=reason, plan_price=71000)
    ledger.claim_intent(_D, ticker)
    ledger.finalize_intent(
        _D, ticker, status="submitted", kis_order_no=f"NO-{ticker}",
        qty=qty, executed_date=_D1,
    )


# ── 1) 호출 예산 ────────────────────────────────────────────────────────────


def test_nothing_to_confirm_means_no_kis_call(ledger):
    """주문이 없던 날의 체결 확인은 **KIS 호출 0건**이다."""
    rec = reconcile_fills(ledger=ledger, trade_client=_ExplodingTC(), now=_NOW)

    assert rec.checked == 0
    assert rec.kis_calls == 0
    assert rec.notable is False  # 알릴 것도 없다


def test_one_call_confirms_every_order_of_the_day(ledger):
    """종목이 몇 개든 확인은 **한 번**이다 (당일 체결 조회가 전부를 돌려준다)."""
    for t in ("005930", "000660", "035720"):
        _submitted(ledger, t)
    tc = _TC(
        [
            {"order_no": f"NO-{t}", "ticker": t, "side": "buy",
             "filled_qty": 3, "avg_price": 71500.0}
            for t in ("005930", "000660", "035720")
        ]
    )

    rec = reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    assert tc.calls == 1
    assert rec.kis_calls == 1
    assert len(rec.newly_filled) == 3


def test_confirmed_orders_are_not_asked_again(ledger):
    """전량 체결은 되돌아오지 않는다 — 두 번째 확인은 묻지 않는다."""
    _submitted(ledger)
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
               "filled_qty": 3, "avg_price": 71500.0}])
    reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    again = reconcile_fills(ledger=ledger, trade_client=_ExplodingTC(), now=_NOW)

    assert again.checked == 0
    assert again.kis_calls == 0


# ── 2) 원장에 적히는 사실 ───────────────────────────────────────────────────


def test_fill_price_and_qty_land_in_the_ledger(ledger):
    _submitted(ledger, qty=3)
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
               "filled_qty": 3, "avg_price": 71500.0}])

    reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    row = ledger.orders_for_day(_D)[0]
    assert row["filled_qty"] == 3
    assert row["fill_price"] == 71500.0
    assert row["fill_status"] == FILL_FILLED
    assert row["fill_checked_at"]
    # 접수 수량은 **덮이지 않는다** — 계획과 실제가 각자 자리를 갖는다.
    assert row["ordered_qty"] == 3


def test_partial_fill_keeps_both_numbers(ledger):
    """1주만 붙은 3주 주문 — "3주 샀다"고 말하지 않는다."""
    _submitted(ledger, qty=3)
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
               "filled_qty": 1, "avg_price": 71500.0}])

    rec = reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    row = ledger.orders_for_day(_D)[0]
    assert (row["ordered_qty"], row["filled_qty"]) == (3, 1)
    assert row["fill_status"] == FILL_PARTIAL
    assert len(rec.still_open) == 1  # 잔량이 남았다


def test_missing_from_the_fill_list_is_unfilled_not_unknown(ledger):
    """조회는 성공했고 그 주문이 목록에 없다 = **미체결**이다(모름이 아니다)."""
    _submitted(ledger)

    rec = reconcile_fills(ledger=ledger, trade_client=_TC([]), now=_NOW)

    assert ledger.orders_for_day(_D)[0]["fill_status"] == FILL_UNFILLED
    assert rec.newly_filled == ()
    assert len(rec.still_open) == 1


def test_a_failed_query_does_not_write_unfilled(ledger):
    """조회 실패를 "안 붙었다"로 적으면 **모름이 사실로 굳는다.**"""
    _submitted(ledger)

    rec = reconcile_fills(ledger=ledger, trade_client=_TC(raises=True), now=_NOW)

    assert rec.error is not None
    assert rec.notable is True  # 실패는 반드시 알린다
    assert ledger.orders_for_day(_D)[0]["fill_status"] is None  # 손대지 않았다


def test_missing_trade_client_is_surfaced_not_swallowed(ledger):
    _submitted(ledger)

    rec = reconcile_fills(ledger=ledger, trade_client=None, now=_NOW)

    assert "KIS_TRADE_" in (rec.error or "")
    assert rec.kis_calls == 0


def test_same_fill_is_not_announced_twice(ledger):
    """부분체결이 그대로면 재확인은 "새 체결"을 만들지 않는다(알림 소음 금지)."""
    _submitted(ledger, qty=3)
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
               "filled_qty": 1, "avg_price": 71500.0}])
    reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    again = reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    assert again.checked == 1  # 잔량이 남아 다시 물었고
    assert again.newly_filled == ()  # 새 소식은 없다


def test_more_shares_filled_later_is_news(ledger):
    _submitted(ledger, qty=3)
    reconcile_fills(
        ledger=ledger,
        trade_client=_TC([{"order_no": "NO-005930", "ticker": "005930",
                           "side": "buy", "filled_qty": 1, "avg_price": 71500.0}]),
        now=_NOW,
    )

    rec = reconcile_fills(
        ledger=ledger,
        trade_client=_TC([{"order_no": "NO-005930", "ticker": "005930",
                           "side": "buy", "filled_qty": 3, "avg_price": 71600.0}]),
        now=_NOW,
    )

    assert len(rec.newly_filled) == 1
    assert rec.still_open == ()


# ── 3) 문구 ─────────────────────────────────────────────────────────────────


def test_report_says_ticker_qty_price_and_why(ledger):
    _submitted(ledger, qty=3, reason="발굴 선정 (정렬 기준 momentum=1.23)")
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
               "filled_qty": 3, "avg_price": 71500.0}])
    rec = reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    text = format_fill_report(rec)

    assert "매수 005930 3주" in text
    assert "71,500원" in text
    assert "momentum=1.23" in text


def test_report_of_a_sell_says_the_exit_rule(ledger):
    _submitted(ledger, side="sell", qty=2, reason="stop_loss")
    tc = _TC([{"order_no": "NO-005930", "ticker": "005930", "side": "sell",
               "filled_qty": 2, "avg_price": 67000.0}])
    rec = reconcile_fills(ledger=ledger, trade_client=tc, now=_NOW)

    assert "손절선 도달" in format_fill_report(rec)


def test_report_of_a_failure_says_so(tmp_path):
    rec = FillReconciliation(day=_D1, error="KIS 당일 체결 조회 실패 - timeout")

    assert "[실패]" in format_fill_report(rec)


def test_reason_label_does_not_invent_one():
    assert reason_label("") == "사유 기록 없음"
    assert reason_label(None) == "사유 기록 없음"
    assert reason_label("take_profit") == "익절선 도달"
    assert reason_label("account_block") == "계좌 손실 차단기 발동"
    # 모르는 코드는 그대로 통과시킨다 — 삼키지 않는다.
    assert reason_label("무언가 새 사유") == "무언가 새 사유"


# ── 4) "즉시" — 발주 직후 같은 틱에서 확인한다 ──────────────────────────────


class _FullTC(_TC):
    """발주 + 체결 조회를 함께 하는 대역 (발주 틱이 쓰는 표면 전부)."""

    def __init__(self, fills=(), cash=1_000_000.0, equity=1_000_000.0):
        super().__init__(fills)
        self._cash = cash
        self._equity = equity
        self.orders: list = []

    def inquire_balance(self):
        return []

    def inquire_cash_balance(self):
        return {"cash": self._cash, "equity": self._equity}

    def has_order_today(self, ticker):
        return False

    def order_cash_buy(self, ticker, qty):
        self.orders.append(("buy", ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": f"NO-{ticker}"}}


def test_execution_tick_confirms_the_fill_in_the_same_tick(tmp_path, monkeypatch):
    """"체결 즉시"의 실체 — 발주 잡이 주문을 낸 뒤 **그 자리에서** 확인한다."""
    from swing_trader.autotrade.execute import execution_tick
    from swing_trader.autotrade.scheduler import AutotradeStore
    from swing_trader.settings import SettingsStore

    sent: list[str] = []
    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message",
        lambda chat_id, text: sent.append(text) or True,
    )
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    led = PaperLedger(tmp_path / "swing-trader.db")
    led.record_pending_intent(_D, "005930", "buy", 3, reason="발굴 선정",
                              plan_price=71000, max_positions=5)
    tc = _FullTC(fills=[{"order_no": "NO-005930", "ticker": "005930",
                         "side": "buy", "filled_qty": 3, "avg_price": 71500.0}])

    execution_tick(
        settings=settings, ledger=led, data_source=None, trade_client=tc,
        now=datetime(2026, 5, 20, 9, 5),
    )

    row = led.orders_for_day(_D)[0]
    assert row["fill_status"] == FILL_FILLED
    assert row["fill_price"] == 71500.0
    assert any("[체결]" in t and "71,500원" in t for t in sent)


def test_a_tick_that_submitted_nothing_does_not_ask_kis_about_fills(tmp_path):
    """집행할 의도가 없던 날은 체결 조회도 0건이다."""
    from swing_trader.autotrade.execute import execution_tick
    from swing_trader.autotrade.scheduler import AutotradeStore
    from swing_trader.settings import SettingsStore

    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    led = PaperLedger(tmp_path / "swing-trader.db")
    tc = _FullTC()

    execution_tick(
        settings=settings, ledger=led, data_source=None, trade_client=tc,
        now=datetime(2026, 5, 20, 9, 5),
    )

    assert tc.calls == 0
