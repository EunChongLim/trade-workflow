"""전일 기준 손익 · 체결이 붙은 주문 (S1이 조종석에 되돌려 준 것).

계약 §6이 "아직 못 채우는 값"으로 남겨 둔 칸 둘을 여기서 채운다.

| 칸 | 예전 | 지금 |
|---|---|---|
| ``account.pnl_today`` | 항상 null (전일 기준 자산이 없다) | 매일 남긴 기준선과의 차 |
| ``orders_today[].price`` | 계획 기준가 (원장이 체결가를 모른다) | 확인한 체결가 |

그리고 **여전히 지어내지 않는다** — 기준선이 없는 날의 손익은 0이 아니라
null이고, 아직 확인하지 않은 주문의 상태는 "체결"이 아니라 "접수"다.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from swing_trader.autotrade.order_window import KST
from swing_trader.cockpit import CockpitStore, build_snapshot, build_today
from swing_trader.cockpit.hooks import refresh_snapshot
from swing_trader.cockpit.read_model import build_orders_section

from .conftest import (
    NOW,
    BrokenTradeClient,
    FakeAutotradeStore,
    FakeDataSource,
    FakeTradeClient,
)

_D = date(2026, 8, 18)
_TODAY = date(2026, 8, 19)


# ── 전일 기준 자산 ──────────────────────────────────────────────────────────


def test_no_baseline_means_null_not_zero(settings):
    snap = build_snapshot(
        now=NOW, trade_client=FakeTradeClient(), data_source=FakeDataSource(),
        active_spec=None, equity_baseline=None,
    )

    assert snap["account"]["pnl_today"] is None
    assert snap["account"]["pnl_today_pct"] is None
    assert snap["account"]["baseline_date"] is None


def test_yesterdays_equity_becomes_todays_pnl():
    snap = build_snapshot(
        now=NOW,
        trade_client=FakeTradeClient(equity=10_120_000.0),
        data_source=FakeDataSource(), active_spec=None,
        equity_baseline=(_D, 10_000_000.0),
    )

    account = snap["account"]
    assert account["pnl_today"] == 120_000.0
    assert account["pnl_today_pct"] == pytest.approx(0.012)
    # **무엇과 비교했는지** 말한다 — 연휴 뒤엔 "전일"이 나흘 전일 수 있다.
    assert account["baseline_date"] == "2026-08-18"
    assert account["baseline_value"] == 10_000_000.0


def test_the_baseline_survives_a_holiday_gap(settings):
    store = CockpitStore(settings)
    store.record_equity(date(2026, 8, 14), 9_800_000.0)  # 금요일
    store.record_equity(date(2026, 8, 17), 10_000_000.0)  # 월요일

    assert store.equity_baseline(date(2026, 8, 19)) == (date(2026, 8, 17), 10_000_000.0)


def test_the_same_day_is_not_its_own_baseline(settings):
    store = CockpitStore(settings)
    store.record_equity(_TODAY, 10_120_000.0)

    assert store.equity_baseline(_TODAY) is None  # 오늘과 오늘을 빼면 언제나 0이다


def test_a_second_look_on_the_same_day_wins(settings):
    store = CockpitStore(settings)
    store.record_equity(_TODAY, 10_000_000.0)
    store.record_equity(_TODAY, 10_120_000.0)

    assert store.equity_baseline(date(2026, 8, 20)) == (_TODAY, 10_120_000.0)


def test_a_failed_lookup_does_not_become_a_baseline(settings):
    """실패를 0으로 적으면 내일 손익이 "하루 만에 전 재산이 생겼다"가 된다."""
    refresh_snapshot(
        settings, trade_client=BrokenTradeClient(), data_source=FakeDataSource(),
        now=NOW,
    )

    assert CockpitStore(settings).equity_baseline(date(2026, 8, 20)) is None


def test_looking_at_the_account_records_tomorrows_baseline(settings):
    refresh_snapshot(
        settings, trade_client=FakeTradeClient(equity=10_120_000.0),
        data_source=FakeDataSource(), now=NOW,
    )

    assert CockpitStore(settings).equity_baseline(date(2026, 8, 20)) == (
        _TODAY, 10_120_000.0
    )


def test_refresh_returns_the_snapshot_it_saved(settings):
    snap = refresh_snapshot(
        settings, trade_client=FakeTradeClient(), data_source=FakeDataSource(),
        now=NOW,
    )

    assert snap is not None
    assert snap == CockpitStore(settings).get_snapshot()


# ── 체결이 붙은 주문 ────────────────────────────────────────────────────────


def _submitted(ledger, *, ticker="005930", qty=3):
    ledger.record_pending_intent(_D, ticker, "buy", qty,
                                 reason="발굴 선정", plan_price=71_000.0)
    ledger.claim_intent(_D, ticker)
    ledger.finalize_intent(_D, ticker, status="submitted",
                           kis_order_no=f"NO-{ticker}", qty=qty,
                           executed_date=_TODAY)


def _items(ledger):
    now = datetime(2026, 8, 19, 18, 20, tzinfo=KST)
    return build_orders_section(ledger, now=now, as_of="x")["items"]


def test_an_unconfirmed_order_is_still_just_submitted(ledger):
    """아직 안 물어봤으면 "체결"이라고 말하지 않는다."""
    _submitted(ledger)

    item = _items(ledger)[0]
    assert item["state"] == "접수"
    assert item["price"] == 71_000.0  # 계획 기준가
    assert item["fill_price"] is None
    assert item["filled_qty"] is None


def test_a_confirmed_fill_shows_the_real_price(ledger):
    from swing_trader.autotrade.ledger import FILL_FILLED

    _submitted(ledger)
    ledger.record_fill(_D, "005930", filled_qty=3, fill_price=71_500.0,
                       fill_status=FILL_FILLED)

    item = _items(ledger)[0]
    assert item["state"] == "체결"
    assert item["price"] == 71_500.0
    assert item["fill_price"] == 71_500.0
    assert item["plan_price"] == 71_000.0  # 계획도 사라지지 않는다
    assert item["filled_qty"] == 3


def test_a_partial_fill_says_partial(ledger):
    from swing_trader.autotrade.ledger import FILL_PARTIAL

    _submitted(ledger, qty=3)
    ledger.record_fill(_D, "005930", filled_qty=1, fill_price=71_500.0,
                       fill_status=FILL_PARTIAL)

    item = _items(ledger)[0]
    assert item["state"] == "일부 체결"
    assert (item["qty"], item["filled_qty"]) == (3, 1)


def test_a_checked_but_unfilled_order_is_not_the_same_as_unchecked(ledger):
    from swing_trader.autotrade.ledger import FILL_UNFILLED

    _submitted(ledger)
    ledger.record_fill(_D, "005930", filled_qty=0, fill_price=0.0,
                       fill_status=FILL_UNFILLED)

    assert _items(ledger)[0]["state"] == "접수(미체결)"


def test_the_entry_reason_reaches_the_cockpit(ledger):
    """"왜 샀는지"가 예전에는 항상 null이었다."""
    _submitted(ledger)

    assert _items(ledger)[0]["reason"] == "발굴 선정"


# ── 읽기 경로는 여전히 KIS를 보지 않는다 ────────────────────────────────────


def test_reading_today_still_costs_zero_kis_calls(settings, ledger):
    refresh_snapshot(
        settings, trade_client=FakeTradeClient(), data_source=FakeDataSource(),
        now=NOW,
    )

    payload = build_today(
        now=NOW, snapshot=CockpitStore(settings).get_snapshot(),
        autotrade_store=FakeAutotradeStore(), ledger=ledger,
        cockpit_store=CockpitStore(settings), scheduler_running=False,
    )

    assert payload["status"] == "ok"
    assert payload["account"]["status"] == "ok"
