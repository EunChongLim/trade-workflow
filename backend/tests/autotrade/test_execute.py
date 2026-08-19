"""발주 잡 — 익일 개장 직후 pending 의도 집행 (ADR 0005 개정 2026-08-18).

결정적: 주입 now / 실제 PaperLedger(tmp) / fake trade_client·data_source /
실제 SettingsStore(tmp). KIS 호출 0 · APScheduler 비의존.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from swing_trader.autotrade.execute import (
    MAX_INTENT_AGE_DAYS,
    ExecutionOutcome,
    is_after_open,
    run_execution,
)
from swing_trader.autotrade.ledger import PaperLedger
from swing_trader.autotrade.scheduler import AutotradeStore
from swing_trader.data_sources.errors import DataSourceError
from swing_trader.settings import SettingsStore

# 2026-05-19(화) 발굴 → 2026-05-20(수) 09:05 집행. 둘 다 평일.
_D = date(2026, 5, 19)
_D1 = date(2026, 5, 20)
_OPEN = datetime(2026, 5, 20, 9, 5)


class _TC:
    def __init__(self, held=(), orders_today=(), cash=1_000_000.0,
                 equity=1_000_000.0, reject=()):
        self.orders: list = []
        self._held = [dict(h) for h in held]
        self._orders_today = set(orders_today)
        self._cash = cash
        self._equity = equity
        self._reject = set(reject)

    def inquire_balance(self):
        return self._held

    def inquire_cash_balance(self):
        return {"cash": self._cash, "equity": self._equity}

    def has_order_today(self, ticker):
        return ticker in self._orders_today

    def _order(self, ticker, qty, side):
        if ticker in self._reject:
            raise DataSourceError(
                source="kis-trade", query=ticker, cause=RuntimeError("거부")
            )
        self.orders.append((side, ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": f"NO-{ticker}"}}

    def order_cash_buy(self, ticker, qty):
        return self._order(ticker, qty, "buy")

    def order_cash_sell(self, ticker, qty):
        return self._order(ticker, qty, "sell")


class _DS:
    """D+1 시가만 주는 fake — 발주 시점 재사이징 기준가."""

    def __init__(self, opens=None, raises=False):
        self._opens = opens or {}
        self._raises = raises

    def get_ohlcv(self, tickers, s, e):
        if self._raises:
            raise RuntimeError("KIS down")
        t = tickers[0]
        if t not in self._opens:
            return pd.DataFrame()
        px = self._opens[t]
        return pd.DataFrame(
            [{"date": s, "ticker": t, "open": px, "high": px,
              "low": px, "close": px}]
        )


@pytest.fixture()
def env(tmp_path):
    led = PaperLedger(tmp_path / "swing-trader.db")
    store = AutotradeStore(SettingsStore(tmp_path / "settings.json"))
    store.set_active_spec({"nodes": [], "edges": []})
    return led, store


def _plan_buy(led, d=_D, ticker="005930", qty=2, price=100_000.0,
              max_positions=5, commission=0.0, mult=1.0):
    led.record_pending_intent(
        d, ticker, "buy", qty, plan_price=price, size_multiplier=mult,
        max_positions=max_positions, commission_pct=commission,
    )


def test_executes_yesterdays_intent_at_open(env):
    # 시각 독립 — 집행 판정도 OrderWindowGuard도 주입한 09:05만 본다. 가드가
    # 벽시계를 보던 시절엔 장 밖에서 이 테스트를 돌리면 의도가 rejected로
    # 소각됐다(c366797). 그 주입이 유일 경로임을 여기서 계속 붙잡는다.
    led, store = env
    _plan_buy(led)
    tc = _TC()
    out = run_execution(
        now=_OPEN, store=store, ledger=led, trade_client=tc,
        data_source=_DS({"005930": 100_000.0}),
    )
    assert out.result == "ran" and out.submitted == 1
    assert tc.orders == [("buy", "005930", 2)]
    # 의도는 종결되고 집행일이 남는다 — 의도일(D) ≠ 집행일(D+1)
    assert led.open_intents() == []
    (row,) = led.orders_for_day(_D)
    assert row["submit_status"] == "submitted"
    assert row["kis_order_no"] == "NO-005930"
    assert row["executed_date"] == _D1.isoformat()


def test_second_run_same_day_does_not_reorder(env):
    # cron + 기동 catch-up이 같은 날 둘 다 돌아도 두 번 사지 않는다
    # (claim CAS = 일 경계를 넘는 멱등의 실체).
    led, store = env
    _plan_buy(led)
    tc = _TC()
    run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                  data_source=_DS({"005930": 100_000.0}))
    again = run_execution(
        now=datetime(2026, 5, 20, 11, 0), store=store, ledger=led,
        trade_client=tc, data_source=_DS({"005930": 100_000.0}),
    )
    assert again.result == "nothing_pending"
    assert tc.orders == [("buy", "005930", 2)]  # 한 번뿐


def test_todays_own_intent_is_not_executed_yet(env):
    # 오늘 15:40에 만들어질 의도를 같은 날 집행하면 "익일 진입"이 무너진다.
    led, store = env
    _plan_buy(led, d=_D1)
    tc = _TC()
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS({"005930": 100_000.0}))
    assert out.result == "nothing_pending"
    assert tc.orders == []
    assert len(led.open_intents()) == 1  # 그대로 살아 있다


def test_stale_intent_expires_instead_of_executing(env):
    # 묵은 의도를 무조건 집행하지 않는다 — 전황식은 짧은 익절 누적이라
    # 며칠 지난 신호는 미뤄진 게 아니라 없어진 것.
    led, store = env
    stale = date(2026, 5, 20 - MAX_INTENT_AGE_DAYS - 1)
    _plan_buy(led, d=stale)
    tc = _TC()
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS({"005930": 100_000.0}))
    assert out.expired == 1 and out.submitted == 0
    assert tc.orders == []
    assert led.orders_for_day(stale)[0]["submit_status"] == "expired"
    assert "만료" in " ".join(out.details)


def test_friday_intent_still_executes_on_monday(env):
    # 만료 상한 3일의 하한 근거 — 금요일 발굴 → 월요일 집행(3 달력일).
    led, store = env
    friday, monday = date(2026, 5, 15), date(2026, 5, 18)
    assert (monday - friday).days == MAX_INTENT_AGE_DAYS
    _plan_buy(led, d=friday)
    tc = _TC()
    out = run_execution(
        now=datetime(2026, 5, 18, 9, 5), store=store, ledger=led,
        trade_client=tc, data_source=_DS({"005930": 100_000.0}),
    )
    assert out.submitted == 1 and out.expired == 0


def test_sell_intent_clamped_to_current_kis_holding(env):
    # 포지션 진실원본 = KIS. 사이에 수동 매도가 있었으면 보유분만 판다.
    led, store = env
    led.record_pending_intent(_D, "005930", "sell", 10, reason="stop_loss")
    tc = _TC(held=[{"ticker": "005930", "qty": 4, "avg_price": 100.0}])
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS())
    assert tc.orders == [("sell", "005930", 4)]
    assert out.submitted == 1
    assert led.orders_for_day(_D)[0]["ordered_qty"] == 4


def test_sell_intent_skipped_when_position_gone(env):
    led, store = env
    led.record_pending_intent(_D, "005930", "sell", 10, reason="take_profit")
    tc = _TC(held=[])
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS())
    assert tc.orders == [] and out.skipped == 1
    row = led.orders_for_day(_D)[0]
    assert row["submit_status"] == "skipped" and "보유 없음" in row["intent_reason"]


def test_buy_qty_is_resized_at_next_day_open(env):
    # 감사 §4-2 — 백테스트가 D+1 시가로 사이징하는데 실거래는 D 종가로
    # 했다. 발주가 갈린 지금은 발주 잡이 D+1 시가로 다시 센다.
    led, store = env
    _plan_buy(led, qty=2, price=100_000.0, max_positions=5, commission=0.0)
    tc = _TC(cash=1_000_000.0, equity=1_000_000.0)  # 균등몫 200,000
    out = run_execution(
        now=_OPEN, store=store, ledger=led, trade_client=tc,
        data_source=_DS({"005930": 50_000.0}),  # 시가가 반토막 → 4주
    )
    assert tc.orders == [("buy", "005930", 4)]
    assert out.submitted == 1
    assert led.orders_for_day(_D)[0]["ordered_qty"] == 4


def test_buy_falls_back_to_planned_qty_when_open_unavailable(env):
    # 시가를 못 구해도 집행은 계속된다 — 발굴이 계산해 둔 수량이 폴백.
    led, store = env
    _plan_buy(led, qty=2, price=100_000.0)
    tc = _TC()
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS(raises=True))
    assert tc.orders == [("buy", "005930", 2)]
    assert "계획 수량" in " ".join(out.details)


def test_buy_skipped_when_resize_yields_zero(env):
    led, store = env
    _plan_buy(led, qty=2, price=100_000.0, max_positions=5)
    tc = _TC(cash=0.0, equity=0.0)
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS({"005930": 100_000.0}))
    assert tc.orders == [] and out.skipped == 1
    assert led.orders_for_day(_D)[0]["submit_status"] == "skipped"


def test_rejection_is_recorded_and_not_retried(env):
    # ADR 0005: 거부는 가정 체결 없이 표면화하고 재시도하지 않는다.
    led, store = env
    _plan_buy(led)
    tc = _TC(reject={"005930"})
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS({"005930": 100_000.0}))
    assert out.rejected == 1 and tc.orders == []
    assert led.orders_for_day(_D)[0]["submit_status"] == "rejected"
    assert led.open_intents() == []  # 재시도 대상으로 남지 않는다


def test_skips_when_kis_already_has_order_today(env):
    # 선점 직후 crash로 결과를 못 적은 경우의 안전망(KIS 당일 ccld).
    led, store = env
    _plan_buy(led)
    tc = _TC(orders_today={"005930"})
    out = run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                        data_source=_DS({"005930": 100_000.0}))
    assert tc.orders == [] and out.skipped == 1


def test_sells_are_executed_before_buys(env):
    led, store = env
    led.record_pending_intent(_D, "000660", "buy", 1, plan_price=1000.0)
    led.record_pending_intent(_D, "005930", "sell", 1, reason="stop_loss")
    tc = _TC(held=[{"ticker": "005930", "qty": 1, "avg_price": 100.0}])
    run_execution(now=_OPEN, store=store, ledger=led, trade_client=tc,
                  data_source=_DS())
    assert [o[0] for o in tc.orders] == ["sell", "buy"]


def test_outside_session_leaves_intents_untouched(env):
    # 장 밖 기동이 의도를 rejected로 소각하면 그날 매매가 사라진다.
    led, store = env
    _plan_buy(led)
    tc = _TC()
    for moment in (
        datetime(2026, 5, 20, 8, 30),   # 개장 전
        datetime(2026, 5, 20, 9, 2),    # 09:00~09:05 사이(발주 시각 전)
        datetime(2026, 5, 20, 16, 0),   # 마감 후
    ):
        out = run_execution(now=moment, store=store, ledger=led,
                            trade_client=tc, data_source=_DS())
        assert out.result == "outside_session"
    assert tc.orders == []
    assert len(led.open_intents()) == 1


def test_weekend_is_noop(env):
    led, store = env
    _plan_buy(led)
    out = run_execution(
        now=datetime(2026, 5, 23, 9, 5),  # 토요일
        store=store, ledger=led, trade_client=_TC(), data_source=_DS(),
    )
    assert out.result == "not_business_day"
    assert len(led.open_intents()) == 1


def test_no_active_spec_or_stopped_is_noop(env, tmp_path):
    led, store = env
    _plan_buy(led)
    store.clear_active_spec()
    out = run_execution(now=_OPEN, store=store, ledger=led,
                        trade_client=_TC(), data_source=_DS())
    assert out.result == "no_active_spec"

    store.set_active_spec({"nodes": [], "edges": []})
    store.set_stopped("KIS down")
    out = run_execution(now=_OPEN, store=store, ledger=led,
                        trade_client=_TC(), data_source=_DS())
    assert out.result == "stopped" and out.error == "KIS down"
    assert len(led.open_intents()) == 1  # 의도는 보존(재활성 시 만료 판단)


def test_missing_trade_client_is_surfaced_not_silent(env):
    # 의도는 쌓이는데 계좌엔 아무것도 안 나가는 상태가 조용히 지속되는 것이
    # 이 감사가 지적한 실패 형태다.
    led, store = env
    _plan_buy(led)
    out = run_execution(now=_OPEN, store=store, ledger=led,
                        trade_client=None, data_source=_DS())
    assert out.result == "no_trade_client"
    assert out.error and "1건" in out.error
    assert len(led.open_intents()) == 1


def test_is_after_open_uses_kst_for_aware_now():
    # UTC 00:05 = KST 09:05 — tz-aware now도 KST 벽시계로 판정.
    assert is_after_open(datetime(2026, 5, 20, 0, 5, tzinfo=timezone.utc)) is True
    assert is_after_open(datetime(2026, 5, 19, 23, 59, tzinfo=timezone.utc)) is False


def test_outcome_touched_counts_every_intent_it_closed():
    o = ExecutionOutcome(trade_day=_D1, result="ran", submitted=1,
                         rejected=2, expired=3, skipped=4)
    assert o.touched == 10


def test_execution_tick_surfaces_failure_instead_of_swallowing(
    tmp_path, monkeypatch
):
    # APScheduler가 조용히 삼키는 경로를 없앤다 — 자격 판정 단계 예외도
    # 결과 문자열 + 알림으로 나간다.
    from swing_trader.autotrade.execute import execution_tick

    seen: list = []
    monkeypatch.setattr(
        "swing_trader.autotrade.report.notify_execution",
        lambda settings, outcome: seen.append(outcome) or True,
    )

    class _BoomLedger:
        def open_intents(self):
            raise RuntimeError("db locked")

    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    out = execution_tick(
        settings=settings, ledger=_BoomLedger(), data_source=_DS(),
        trade_client=_TC(), now=_OPEN,
    )
    # ADR 0005 개정 S4의 실패 판별자 그대로 — 시도+raise = 전역 중지 + 표면화.
    assert out == "stopped_on_error"
    (outcome,) = seen
    assert outcome.error and "db locked" in outcome.error
    assert outcome.trigger == "cron"
    stopped = AutotradeStore(settings).get_stopped()
    assert stopped is not None and "db locked" in stopped["reason"]


def test_execution_tick_passes_trigger_through(tmp_path, monkeypatch):
    from swing_trader.autotrade.execute import execution_tick

    seen: list = []
    monkeypatch.setattr(
        "swing_trader.autotrade.report.notify_execution",
        lambda settings, outcome: seen.append(outcome) or True,
    )
    led = PaperLedger(tmp_path / "swing-trader.db")
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    _plan_buy(led)
    tc = _TC()
    out = execution_tick(
        settings=settings, ledger=led, data_source=_DS({"005930": 100_000.0}),
        trade_client=tc, now=_OPEN, trigger="startup-catchup",
    )
    assert out == "ran" and tc.orders == [("buy", "005930", 2)]
    assert seen[0].trigger == "startup-catchup"
