"""알림 4종 ①③④ — 아침 브리핑 · 마감 보고 · 이상 (S1).

여기서 못 박는 계약:
  1. 알림 문구는 **조종석 스냅샷과 같은 사실**을 말한다 (두 번 조립 금지).
  2. "모른다"를 0으로 그리지 않는다 (계좌 실패 · 전일 기준 없음).
  3. 이상은 정상 보고에 섞이지 않고 **따로** 나간다.
  4. 잡은 주문을 내지 않는다 — 주문 표면을 만지면 테스트가 터진다.

결정적: 주입 now · 실제 PaperLedger/SettingsStore(tmp) · fake 계좌·시세 ·
fake 전송(텔레그램 실발송 0).
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from swing_trader.autotrade.daily import (
    STALE_DISCOVERY_DAYS,
    Anomaly,
    briefing_tick,
    close_tick,
    detect_anomalies,
    fill_check_tick,
    format_anomalies,
    format_briefing,
    format_close_report,
)
from swing_trader.autotrade.ledger import PaperLedger
from swing_trader.autotrade.scheduler import AutotradeStore
from swing_trader.settings import SettingsStore

_WED = datetime(2026, 5, 20, 8, 30)  # 수요일 아침
_CLOSE = datetime(2026, 5, 20, 16, 0)
_SAT = datetime(2026, 5, 23, 8, 30)
_D = date(2026, 5, 19)
_D1 = date(2026, 5, 20)


# ── 대역 ────────────────────────────────────────────────────────────────────


class _TC:
    def __init__(self, held=(), cash=9_500_000.0, equity=10_120_000.0, fills=()):
        self._held = [dict(h) for h in held]
        self._cash = cash
        self._equity = equity
        self._fills = [dict(f) for f in fills]

    def inquire_balance(self):
        return list(self._held)

    def inquire_cash_balance(self):
        return {"cash": self._cash, "equity": self._equity}

    def recent_fills(self, limit=20):
        return list(self._fills)

    # 주문 표면을 **일부러 두지 않는다** — 알림 잡이 주문을 내면 AttributeError.


class _BrokenTC:
    def inquire_balance(self):
        raise RuntimeError("KIS 잔고 조회 타임아웃")

    def inquire_cash_balance(self):
        raise RuntimeError("KIS 잔고 조회 타임아웃")

    def recent_fills(self, limit=20):
        return []


class _DS:
    def __init__(self, closes=None, names=None):
        self._closes = closes or {}
        self._names = names or {}

    def get_ohlcv(self, tickers, start, end):
        import pandas as pd

        return pd.DataFrame(
            [
                {"ticker": t, "date": pd.Timestamp(end), "open": self._closes[t],
                 "high": self._closes[t], "low": self._closes[t],
                 "close": self._closes[t], "volume": 1}
                for t in tickers
                if t in self._closes
            ]
        )

    def get_ticker_names(self, tickers):
        import pandas as pd

        return pd.DataFrame(
            [{"ticker": t, "name": self._names[t]} for t in tickers if t in self._names]
        )


@pytest.fixture()
def sent(monkeypatch):
    """텔레그램 대역 — **실발송 0**. 보낸 문구를 그대로 모은다."""
    box: list[tuple[str, str]] = []

    def _send(chat_id, text):
        box.append((chat_id, text))
        return True

    monkeypatch.setattr("swing_trader.nodes.library.notify.send_telegram_message", _send)
    return box


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_NOTIFY_CHAT_ID", raising=False)
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("autotrade_notify_chat_id", "123456789")
    ledger = PaperLedger(tmp_path / "swing-trader.db")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    return settings, ledger


def _pending(ledger, ticker="005930", qty=3, reason="발굴 선정 (정렬 기준 mom=1.2)"):
    ledger.record_pending_intent(_D, ticker, "buy", qty, reason=reason, plan_price=71000)


def _submitted(ledger, ticker="005930", qty=3, side="buy", reason="발굴 선정"):
    ledger.record_pending_intent(_D, ticker, side, qty, reason=reason, plan_price=71000)
    ledger.claim_intent(_D, ticker)
    ledger.finalize_intent(
        _D, ticker, status="submitted", kis_order_no=f"NO-{ticker}", qty=qty,
        executed_date=_D1,
    )


# ── 아침 브리핑 ─────────────────────────────────────────────────────────────


def test_briefing_says_what_will_be_ordered_today(env, sent):
    settings, ledger = env
    _pending(ledger)

    result = briefing_tick(
        settings=settings, ledger=ledger, data_source=_DS(),
        trade_client=_TC(), now=_WED,
    )

    assert result == "ran"
    text = sent[0][1]
    assert "[아침 브리핑] 2026-05-20" in text
    assert "매수 005930 3주" in text
    assert "mom=1.2" in text  # 왜 사는지
    assert "10,120,000원" in text  # 계좌


def test_briefing_says_none_when_nothing_is_planned(env, sent):
    settings, ledger = env

    briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                  trade_client=_TC(), now=_WED)

    assert "오늘 집행 예정 주문: 없음" in sent[0][1]


def test_briefing_does_not_hide_a_failed_account_lookup(env, sent):
    settings, ledger = env
    _pending(ledger)

    briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                  trade_client=_BrokenTC(), now=_WED)

    text = sent[0][1]
    assert "계좌: [실패]" in text
    # 그리고 그 실패는 **이상 알림으로도** 나간다 (데이터 미수신).
    assert any("계좌 조회에 실패" in t for _, t in sent)


def test_briefing_is_quiet_on_weekends(env, sent):
    settings, ledger = env
    _pending(ledger)

    assert briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                         trade_client=_TC(), now=_SAT) == "not_business_day"
    assert sent == []


def test_briefing_is_quiet_when_autotrade_is_not_in_use(env, sent):
    """활성 스펙도 집행 예정도 없으면 매일 아침 같은 문구를 보내지 않는다."""
    settings, ledger = env
    AutotradeStore(settings).clear_active_spec()

    assert briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                         trade_client=_TC(), now=_WED) == "no_active_spec"
    assert sent == []


def test_briefing_warns_when_autotrade_is_stopped(env, sent):
    settings, ledger = env
    AutotradeStore(settings).set_stopped("KIS 잔고 조회 실패")
    _pending(ledger)

    briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                  trade_client=_TC(), now=_WED)

    assert "[주의] 자동매매가 중지 상태입니다" in sent[0][1]


# ── 마감 보고 ───────────────────────────────────────────────────────────────


def test_close_report_is_a_pnl_report_not_a_discovery_report(env, sent):
    settings, ledger = env
    _submitted(ledger, qty=3, reason="발굴 선정")

    result = close_tick(
        settings=settings, ledger=ledger,
        data_source=_DS(closes={"005930": 72500.0}, names={"005930": "삼성전자"}),
        trade_client=_TC(
            held=[{"ticker": "005930", "qty": 3, "avg_price": 71500.0}],
            fills=[{"order_no": "NO-005930", "ticker": "005930", "side": "buy",
                    "filled_qty": 3, "avg_price": 71500.0}],
        ),
        now=_CLOSE,
    )

    assert result == "ran"
    text = sent[0][1]
    assert "[장 마감] 2026-05-20" in text
    assert "매수 005930 3주 체결 @ 71,500원" in text
    assert "삼성전자(005930) 3주" in text  # 보유 현황
    assert "+3,000원" in text  # 종목 평가손익 (72500-71500)*3


def test_close_report_compares_with_yesterday_when_a_baseline_exists(env, sent):
    """전일 기준 자산이 있으면 **손익 보고**가 된다 (없으면 모른다고 말한다)."""
    from swing_trader.cockpit import CockpitStore

    settings, ledger = env
    _submitted(ledger)
    CockpitStore(settings).record_equity(date(2026, 5, 19), 10_000_000.0)

    close_tick(settings=settings, ledger=ledger, data_source=_DS(),
               trade_client=_TC(equity=10_120_000.0), now=_CLOSE)

    text = sent[0][1]
    assert "전일 대비: +120,000원 (+1.20%) [2026-05-19 기준]" in text


def test_close_report_admits_it_has_no_baseline(env, sent):
    settings, ledger = env
    _submitted(ledger)

    close_tick(settings=settings, ledger=ledger, data_source=_DS(),
               trade_client=_TC(), now=_CLOSE)

    assert "전일 대비: 모름" in sent[0][1]


def test_close_report_records_todays_equity_for_tomorrow(env, sent):
    """오늘 남긴 기준선이 내일의 손익이 된다 — 그 고리를 여기서 확인한다."""
    from swing_trader.cockpit import CockpitStore

    settings, ledger = env
    _submitted(ledger)

    close_tick(settings=settings, ledger=ledger, data_source=_DS(),
               trade_client=_TC(equity=10_120_000.0), now=_CLOSE)

    baseline = CockpitStore(settings).equity_baseline(date(2026, 5, 21))
    assert baseline == (date(2026, 5, 20), 10_120_000.0)


def test_close_report_confirms_fills_before_reporting(env, sent):
    """접수만 알고 보고하면 "얼마에 샀나"가 빠진다 — 확인이 먼저다."""
    settings, ledger = env
    _submitted(ledger, qty=3)

    close_tick(
        settings=settings, ledger=ledger, data_source=_DS(),
        trade_client=_TC(fills=[{"order_no": "NO-005930", "ticker": "005930",
                                 "side": "buy", "filled_qty": 3,
                                 "avg_price": 71800.0}]),
        now=_CLOSE,
    )

    assert ledger.orders_for_day(_D)[0]["fill_price"] == 71800.0
    assert "71,800원" in sent[-1][1] or any("71,800원" in t for _, t in sent)


def test_close_report_says_a_rejected_order_out_loud(env, sent):
    settings, ledger = env
    ledger.record_pending_intent(_D, "005930", "buy", 3, plan_price=71000)
    ledger.claim_intent(_D, "005930")
    ledger.finalize_intent(_D, "005930", status="rejected", qty=3,
                           executed_date=_D1, reason="주문가능금액 부족")

    close_tick(settings=settings, ledger=ledger, data_source=_DS(),
               trade_client=_TC(), now=_CLOSE)

    joined = "\n".join(t for _, t in sent)
    assert "[실패] 거부" in joined
    assert "주문가능금액 부족" in joined
    assert "[이상]" in joined  # 이상 알림이 따로 나갔다


# ── 이상 감지 ───────────────────────────────────────────────────────────────


def test_no_anomaly_when_everything_is_normal():
    found = detect_anomalies(
        now=_CLOSE,
        snapshot={"account": {"status": "ok"}},
        stopped_reason=None,
        executed_rows=[],
        last_processed_trade_day=date(2026, 5, 19),
    )

    assert found == []


def test_a_stopped_scheduler_is_an_anomaly():
    found = detect_anomalies(
        now=_CLOSE, snapshot=None, stopped_reason="KIS 잔고 조회 실패",
        executed_rows=[], last_processed_trade_day=date(2026, 5, 19),
    )

    assert [a.code for a in found] == ["autotrade_stopped"]
    assert found[0].level == "error"


def test_a_long_silence_from_the_discovery_job_is_an_anomaly():
    """스케줄러가 죽으면 스스로 알릴 수 없다 — 원장의 침묵으로 잡는다."""
    stale = date(2026, 5, 20) - __import__("datetime").timedelta(
        days=STALE_DISCOVERY_DAYS + 1
    )

    found = detect_anomalies(
        now=_CLOSE, snapshot=None, stopped_reason=None, executed_rows=[],
        last_processed_trade_day=stale,
    )

    assert [a.code for a in found] == ["scheduler_stale"]


def test_a_weekend_gap_is_not_an_anomaly():
    """금요일 발굴 후 월요일 아침은 정상이다 (오탐 금지)."""
    found = detect_anomalies(
        now=datetime(2026, 5, 25, 8, 30), snapshot=None, stopped_reason=None,
        executed_rows=[], last_processed_trade_day=date(2026, 5, 22),
    )

    assert found == []


def test_data_errors_are_anomalies_per_section():
    found = detect_anomalies(
        now=_CLOSE,
        snapshot={
            "account": {"status": "error", "error": "타임아웃"},
            "market_gate": {"status": "error", "error": "지수 조회 실패"},
            "positions": {"status": "ok"},
        },
        stopped_reason=None, executed_rows=[],
        last_processed_trade_day=date(2026, 5, 19),
    )

    codes = {a.code for a in found}
    assert codes == {"data_error:account", "data_error:market_gate"}


def test_unfilled_orders_are_a_warning_not_a_failure():
    found = detect_anomalies(
        now=_CLOSE, snapshot=None, stopped_reason=None, executed_rows=[],
        last_processed_trade_day=date(2026, 5, 19), unfilled=2,
    )

    assert [(a.code, a.level) for a in found] == [("unfilled", "warn")]


def test_anomaly_text_tags_severity():
    text = format_anomalies(
        _D1,
        [Anomaly("x", "error", "계좌 조회에 실패했습니다"),
         Anomaly("y", "warn", "안 붙은 주문 1건")],
    )

    assert "[이상] 2026-05-20 2건" in text
    assert "[실패] 계좌 조회에 실패했습니다" in text
    assert "[주의] 안 붙은 주문 1건" in text


def test_anomalies_also_land_on_the_cockpit_alert_feed(env, sent):
    """텔레그램과 화면이 **같은 사건**을 본다."""
    from swing_trader.cockpit import CockpitStore

    settings, ledger = env
    AutotradeStore(settings).set_stopped("KIS 잔고 조회 실패")
    _pending(ledger)

    briefing_tick(settings=settings, ledger=ledger, data_source=_DS(),
                  trade_client=_TC(), now=_WED)

    alerts = CockpitStore(settings).alerts(10)
    assert any("자동매매가 중지 상태" in a["message"] for a in alerts)


# ── 09:20 체결 후속 확인 ────────────────────────────────────────────────────


def test_fill_check_does_nothing_when_there_was_no_order(env, sent):
    settings, ledger = env

    assert fill_check_tick(settings=settings, ledger=ledger,
                           trade_client=_TC(), now=datetime(2026, 5, 20, 9, 20)) == (
        "nothing_to_check"
    )
    assert sent == []


def test_fill_check_announces_a_late_fill(env, sent):
    settings, ledger = env
    _submitted(ledger, qty=3)

    fill_check_tick(
        settings=settings, ledger=ledger,
        trade_client=_TC(fills=[{"order_no": "NO-005930", "ticker": "005930",
                                 "side": "buy", "filled_qty": 3,
                                 "avg_price": 71900.0}]),
        now=datetime(2026, 5, 20, 9, 20),
    )

    assert "[체결]" in sent[0][1]
    assert "71,900원" in sent[0][1]


def test_fill_check_flags_an_order_that_never_filled(env, sent):
    settings, ledger = env
    _submitted(ledger, qty=3)

    fill_check_tick(settings=settings, ledger=ledger, trade_client=_TC(fills=[]),
                    now=datetime(2026, 5, 20, 9, 20))

    joined = "\n".join(t for _, t in sent)
    assert "[이상]" in joined
    assert "체결되지 않은 주문이 1건" in joined


# ── 문구 조립 (순수) ────────────────────────────────────────────────────────


def test_briefing_never_paints_a_missing_number_as_zero():
    text = format_briefing(
        day=_D1,
        snapshot={"account": {"status": "unknown", "message": "아직 조회한 적 없음"}},
        plan_rows=[], stopped_reason=None, has_active_spec=True,
    )

    assert "0원" not in text
    assert "아직 조회한 적 없음" in text


def test_close_report_keeps_a_position_without_a_price():
    text = format_close_report(
        day=_D1,
        snapshot={
            "account": {"status": "ok", "cash": 1.0, "total_value": 2.0,
                        "pnl_today": None},
            "positions": {"status": "ok", "items": [
                {"ticker": "005930", "name": None, "qty": 3,
                 "pnl": None, "pnl_pct": None}
            ]},
        },
        executed_rows=[],
    )

    assert "평가손익 모름" in text
