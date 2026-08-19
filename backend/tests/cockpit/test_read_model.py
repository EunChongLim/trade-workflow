"""조종석 읽기 모델 — **"실패"와 "없음"과 "아직 안 봄"을 가르는 것이 요점이다.**

전수 테스트 F-5/F-12/F-13이 전부 이 구분이 없어서 생긴 결함이었다. 그래서
여기 있는 단언의 절반은 "값이 맞다"가 아니라 **"두 상황의 응답이 서로 다르다"**다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from swing_trader.autotrade.order_window import KST
from swing_trader.cockpit import STATUS_ERROR, STATUS_OK, STATUS_UNKNOWN, build_snapshot, build_today
from swing_trader.cockpit.read_model import (
    TOP_NEVER_REFRESHED,
    TOP_OK,
    build_account_section,
    build_market_gate_section,
    build_orders_section,
    build_positions_section,
    exit_levels_for,
    next_job_after,
    paper_exit_params,
)
from swing_trader.cockpit.store import CockpitStore

from .conftest import (
    NOW,
    BrokenAutotradeStore,
    BrokenLedger,
    BrokenTradeClient,
    FakeAutotradeStore,
    FakeDataSource,
    FakeTradeClient,
    paper_spec,
    with_market_gate,
)

AS_OF = NOW.isoformat()
TODAY = NOW.date()


# ── 보유 종목: 없음(ok+[]) vs 실패(error) ───────────────────────────────────


def test_no_positions_is_ok_with_an_empty_list():
    """보유 0건은 **아는 사실**이다 — 실패가 아니다."""
    section = build_positions_section(
        FakeTradeClient(held=[]), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=None
    )
    assert section["status"] == STATUS_OK
    assert section["items"] == []
    assert section["error"] is None


def test_a_failed_balance_lookup_is_an_error_not_an_empty_list():
    section = build_positions_section(
        BrokenTradeClient(), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=None
    )
    assert section["status"] == STATUS_ERROR
    assert "타임아웃" in section["error"]
    assert section["items"] == []


def test_empty_and_failed_are_different_responses():
    """이 작업의 핵심 — 두 응답이 **구조적으로** 갈린다."""
    empty = build_positions_section(
        FakeTradeClient(held=[]), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=None
    )
    failed = build_positions_section(
        BrokenTradeClient(), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=None
    )
    assert empty["status"] != failed["status"]
    assert (empty["error"] is None) and (failed["error"] is not None)


def test_positions_carry_price_and_pnl_when_quotes_are_available():
    held = [{"ticker": "005930", "qty": 3, "avg_price": 71000.0}]
    section = build_positions_section(
        FakeTradeClient(held=held),
        FakeDataSource(closes={"005930": 72500.0}, names={"005930": "삼성전자"}),
        as_of=AS_OF,
        today=TODAY,
        active_spec=None,
    )
    item = section["items"][0]
    assert item["name"] == "삼성전자"
    assert item["current_price"] == 72500.0
    assert item["pnl"] == pytest.approx(4500.0)
    assert item["pnl_pct"] == pytest.approx(0.021127, abs=1e-5)


def test_a_missing_quote_leaves_price_null_not_zero():
    """시세를 못 구한 것과 0원인 것은 다르다 — 섹션은 그래도 ok(보유는 안다)."""
    held = [{"ticker": "005930", "qty": 3, "avg_price": 71000.0}]
    section = build_positions_section(
        FakeTradeClient(held=held), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=None
    )
    assert section["status"] == STATUS_OK
    item = section["items"][0]
    assert item["current_price"] is None
    assert item["pnl"] is None and item["pnl_pct"] is None
    assert item["qty"] == 3  # 아는 것은 그대로 보여 준다


# ── 청산선: 무인에서 청산을 하는 것은 Trade 파라미터다 ──────────────────────


def test_exit_levels_come_from_the_active_spec_trade_params():
    spec = paper_spec(stop_loss_pct=0.05, take_profit_pct=0.05)
    assert paper_exit_params(spec)["stop_loss_pct"] == 0.05
    held = [{"ticker": "005930", "qty": 3, "avg_price": 71000.0}]
    section = build_positions_section(
        FakeTradeClient(held=held), FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=spec
    )
    levels = section["items"][0]["exit_levels"]
    assert levels["stop_loss"] == pytest.approx(67450.0)
    assert levels["take_profit"] == pytest.approx(74550.0)


def test_exit_levels_are_null_when_the_spec_does_not_set_them():
    """못 구한 값은 null이지 0이 아니다 — 0이면 "손절선이 0원"이 된다."""
    section = build_positions_section(
        FakeTradeClient(held=[{"ticker": "005930", "qty": 1, "avg_price": 71000.0}]),
        FakeDataSource(),
        as_of=AS_OF,
        today=TODAY,
        active_spec=paper_spec(),
    )
    assert section["items"][0]["exit_levels"] == {"stop_loss": None, "take_profit": None}


def test_exit_levels_are_null_without_an_entry_price():
    assert exit_levels_for(None, {"stop_loss_pct": 0.05}) == {
        "stop_loss": None,
        "take_profit": None,
    }


def test_a_bypassed_paper_trade_node_does_not_supply_exit_levels():
    spec = paper_spec(stop_loss_pct=0.05)
    spec["nodes"][1]["disabled"] = True
    assert paper_exit_params(spec) == {}


# ── 계좌 ────────────────────────────────────────────────────────────────────


def test_account_reports_cash_and_total_value():
    section = build_account_section(FakeTradeClient(), as_of=AS_OF)
    assert section["status"] == STATUS_OK
    assert section["cash"] == 9_500_000.0
    assert section["total_value"] == 10_120_000.0


def test_account_pnl_today_is_null_because_there_is_no_baseline():
    """0으로 채우면 "오늘 변동 없음"이라는 거짓말이 된다."""
    section = build_account_section(FakeTradeClient(), as_of=AS_OF)
    assert section["pnl_today"] is None and section["pnl_today_pct"] is None


def test_a_missing_trade_client_is_an_error_with_a_readable_reason():
    section = build_account_section(None, as_of=AS_OF)
    assert section["status"] == STATUS_ERROR
    assert "KIS_TRADE_" in section["error"]
    assert section["cash"] is None  # 0원이 아니다


# ── 시황 게이트 ─────────────────────────────────────────────────────────────


def test_market_gate_is_open_when_the_index_is_above_its_moving_average():
    spec = with_market_gate(paper_spec(), index="KOSPI", ma_period=3, direction="above")
    section = build_market_gate_section(
        FakeDataSource(index_closes=[100, 100, 100, 120]),
        as_of=AS_OF,
        today=TODAY,
        active_spec=spec,
    )
    assert section["status"] == STATUS_OK
    assert section["open"] is True
    assert "20" not in section["reason"] or "3일선" in section["reason"]


def test_market_gate_is_closed_when_the_index_is_below():
    spec = with_market_gate(paper_spec(), index="KOSPI", ma_period=3, direction="above")
    section = build_market_gate_section(
        FakeDataSource(index_closes=[100, 100, 100, 80]),
        as_of=AS_OF,
        today=TODAY,
        active_spec=spec,
    )
    assert section["open"] is False


def test_market_gate_verdict_matches_the_node_that_actually_runs():
    """화면의 판정과 계좌에서 도는 판정이 **같은 함수**에서 나온다."""
    from swing_trader.nodes.library.filters import evaluate_market_trend

    ds = FakeDataSource(index_closes=[100, 100, 100, 120])
    verdict = evaluate_market_trend(
        index="KOSPI", ma_period=3, direction="above", data_source=ds, today=TODAY
    )
    spec = with_market_gate(paper_spec(), index="KOSPI", ma_period=3, direction="above")
    section = build_market_gate_section(ds, as_of=AS_OF, today=TODAY, active_spec=spec)
    assert section["open"] is verdict.passes
    assert section["reason"] == verdict.reason


def test_a_spec_without_a_gate_node_says_so_instead_of_failing():
    section = build_market_gate_section(
        FakeDataSource(), as_of=AS_OF, today=TODAY, active_spec=paper_spec()
    )
    assert section["status"] == STATUS_OK  # 실패가 아니다
    assert section["open"] is None  # 판정 불가
    assert "게이트" in section["reason"]


def test_a_broken_index_lookup_is_an_error_not_a_closed_gate():
    """조회 실패를 "닫힘"으로 그리면 사용자는 시장이 나쁜 줄 안다."""
    spec = with_market_gate(paper_spec(), index="KOSPI", ma_period=3)
    section = build_market_gate_section(
        FakeDataSource(index_closes=None), as_of=AS_OF, today=TODAY, active_spec=spec
    )
    assert section["status"] == STATUS_ERROR
    assert section["open"] is None


def test_insufficient_index_history_closes_the_gate_but_says_why():
    spec = with_market_gate(paper_spec(), index="KOSPI", ma_period=20)
    section = build_market_gate_section(
        FakeDataSource(index_closes=[100, 101]), as_of=AS_OF, today=TODAY, active_spec=spec
    )
    assert section["status"] == STATUS_OK
    assert section["open"] is False
    assert "못 미칩니다" in section["reason"]


# ── 오늘 주문 ───────────────────────────────────────────────────────────────


def _record(ledger, *, day, ticker, side="buy", qty=3, reason="", price=71000.0):
    ledger.record_pending_intent(day, ticker, side, qty, reason=reason, plan_price=price)


def test_orders_today_is_empty_when_nothing_happened(ledger):
    section = build_orders_section(ledger, now=NOW, as_of=AS_OF)
    assert section["status"] == STATUS_OK and section["items"] == []


def test_a_broken_ledger_is_an_error_not_an_empty_day():
    section = build_orders_section(BrokenLedger(), now=NOW, as_of=AS_OF)
    assert section["status"] == STATUS_ERROR
    assert "원장" in section["error"]


def test_orders_today_includes_yesterdays_intent_executed_today(ledger):
    """발굴 D / 발주 D+1 — 의도일만 보면 오늘 나간 주문이 목록에서 사라진다."""
    yesterday = TODAY - timedelta(days=1)
    _record(ledger, day=yesterday, ticker="005930")
    ledger.claim_intent(yesterday, "005930")
    ledger.finalize_intent(
        yesterday, "005930", status="submitted", kis_order_no="X1", executed_date=TODAY
    )
    section = build_orders_section(ledger, now=NOW, as_of=AS_OF)
    assert [i["ticker"] for i in section["items"]] == ["005930"]
    item = section["items"][0]
    assert item["state"] == "접수"  # 체결이 아니다 — 원장은 체결을 모른다
    assert item["side"] == "매수"
    assert item["intent_date"] == yesterday.isoformat()
    assert item["executed_date"] == TODAY.isoformat()


def test_the_order_time_is_the_execution_time_not_the_intent_time(ledger):
    """어제 15:40에 판정하고 오늘 09:05에 나간 주문의 시각은 09:05다."""
    yesterday = TODAY - timedelta(days=1)
    _record(ledger, day=yesterday, ticker="005930")
    ledger.claim_intent(yesterday, "005930")
    ledger.finalize_intent(yesterday, "005930", status="submitted", executed_date=TODAY)
    rows = ledger.recent_orders(10)
    assert rows[0]["executed_at"] is not None
    assert rows[0]["executed_at"] != rows[0]["recorded_at"]


def test_a_planned_but_unsent_intent_is_labelled_as_planned(ledger):
    _record(ledger, day=TODAY, ticker="000660")
    item = build_orders_section(ledger, now=NOW, as_of=AS_OF)["items"][0]
    assert item["state"] == "계획"
    assert item["price"] == 71000.0


def test_an_entry_order_has_no_reason_because_the_ledger_does_not_store_one(ledger):
    """"왜 샀는지"는 원장에 없다 — 지어내지 않고 null."""
    _record(ledger, day=TODAY, ticker="000660", reason="")
    assert build_orders_section(ledger, now=NOW, as_of=AS_OF)["items"][0]["reason"] is None


def test_an_exit_order_keeps_the_rule_that_fired(ledger):
    _record(ledger, day=TODAY, ticker="000660", side="sell", reason="stop_loss")
    item = build_orders_section(ledger, now=NOW, as_of=AS_OF)["items"][0]
    assert item["reason"] == "stop_loss" and item["side"] == "매도"


def test_a_rejected_order_is_visible_as_failed(ledger):
    _record(ledger, day=TODAY, ticker="000660")
    ledger.claim_intent(TODAY, "000660")
    ledger.finalize_intent(
        TODAY, "000660", status="rejected", executed_date=TODAY, reason="잔고 부족"
    )
    item = build_orders_section(ledger, now=NOW, as_of=AS_OF)["items"][0]
    assert item["state"] == "실패" and item["reason"] == "잔고 부족"


# ── 0과 null은 다른 값이다 (원장이 일부러 가른 것을 읽기 층이 되돌리지 않는다) ──


def _item(**row):
    from swing_trader.cockpit.read_model import _order_item

    return _order_item({"submit_status": "submitted", "side": "buy",
                        "ticker": "005930", "ordered_qty": 3, **row})


def test_an_unknown_fill_price_and_a_zero_one_are_different_answers():
    """``fill_price=null``은 "아직 안 물어봤다"이고 0은 값이다.

    원장이 두 상태를 다른 열 값으로 갖고 있는데(``NULL`` vs ``0``) 읽기 층이
    falsy로 접으면 그 구분이 사라진다. 0원 체결이 현실에 없다는 것은 코드가
    옳다는 근거가 아니라 버그가 아직 안 보인다는 뜻일 뿐이다.
    """
    unknown = _item(plan_price=71000.0, fill_price=None)
    zero = _item(plan_price=71000.0, fill_price=0.0, fill_status="filled")

    assert unknown["fill_price"] is None
    assert zero["fill_price"] == 0.0
    assert unknown != zero


def test_a_zero_fill_price_is_shown_not_replaced_by_the_plan_price():
    """``price``는 "체결가를 확인했는가"로 갈린다 — 그 값이 0이 아닌가가 아니다."""
    zero = _item(plan_price=71000.0, fill_price=0.0, fill_status="filled")
    assert zero["price"] == 0.0

    unknown = _item(plan_price=71000.0, fill_price=None)
    assert unknown["price"] == 71000.0


def test_a_zero_plan_price_is_not_an_unknown_one():
    assert _item(plan_price=0.0)["plan_price"] == 0.0
    assert _item(plan_price=None)["plan_price"] is None


def test_the_ledger_distinction_survives_the_read_model(ledger):
    """원장에 실제로 0을 적어도 읽기 층이 null로 접지 않는다."""
    ledger.record_pending_intent(TODAY, "005930", "buy", 3, plan_price=0.0)
    ledger.claim_intent(TODAY, "005930")
    ledger.finalize_intent(TODAY, "005930", status="submitted", executed_date=TODAY)
    ledger.record_fill(TODAY, "005930", filled_qty=3, fill_price=0.0,
                       fill_status="filled")

    item = build_orders_section(ledger, now=NOW, as_of=AS_OF)["items"][0]
    assert item["plan_price"] == 0.0
    assert item["fill_price"] == 0.0
    assert item["state"] == "체결"


# ── 자동매매 상태 ───────────────────────────────────────────────────────────


def _autotrade(
    spec=None, stopped=None, *, scheduler_running=True, ledger=None, label=None
):
    from swing_trader.cockpit.read_model import build_autotrade_section

    return build_autotrade_section(
        FakeAutotradeStore(spec, stopped, label),
        ledger,
        now=NOW,
        as_of=AS_OF,
        scheduler_running=scheduler_running,
    )


def test_autotrade_is_running_with_an_active_spec_and_a_live_scheduler(ledger):
    section = _autotrade(paper_spec(), ledger=ledger)
    assert section["state"] == "running"
    assert section["active_spec_node_count"] == 2


def test_autotrade_is_waiting_without_an_active_spec(ledger):
    assert _autotrade(None, ledger=ledger)["state"] == "waiting"


def test_autotrade_is_stopped_when_the_daemon_stopped_itself(ledger):
    section = _autotrade(paper_spec(), {"reason": "KIS 인증 실패"}, ledger=ledger)
    assert section["state"] == "stopped"
    assert section["stopped_reason"] == "KIS 인증 실패"


def test_a_spec_without_a_running_scheduler_is_disconnected_not_running(ledger):
    """스케줄러가 안 떠 있으면 15:40에 아무 일도 없다 — "가동 중"은 거짓말이다."""
    section = _autotrade(paper_spec(), scheduler_running=False, ledger=ledger)
    assert section["state"] == "disconnected"
    assert section["next_job"] is None  # 예정된 잡이 없다


def test_the_active_spec_name_is_the_canvas_key_recorded_at_activation(ledger):
    """무인 운영에서 "지금 무슨 전략이 도는가"에 답할 수 있어야 한다."""
    section = _autotrade(
        paper_spec(),
        ledger=ledger,
        label={"key": "user/jeonhwang-v1", "activated_at": "2026-08-19T07:05:00+00:00"},
    )
    assert section["active_spec"] == "user/jeonhwang-v1"
    # 이름만 적으면 조용히 거짓말을 한다 — 활성화 뒤 같은 이름의 캔버스를
    # 고치면 이름은 그대로고 도는 것은 옛 사본이다. 언제 찍은 사본인지 함께 말한다.
    assert section["active_spec_activated_at"] == "2026-08-19T07:05:00+00:00"


def test_a_spec_activated_without_a_name_says_nothing_instead_of_inventing_one(ledger):
    """이 필드가 생기기 전에 활성화된 스펙·이름 없는 초안 — 둘 다 정상이다."""
    section = _autotrade(paper_spec(), ledger=ledger, label=None)
    assert section["active_spec"] is None
    assert section["active_spec_activated_at"] is None
    # "이름을 모른다"이지 "스펙이 없다"가 아니다 — 화면이 쓸 사실은 남는다.
    assert section["state"] == "running"
    assert section["active_spec_node_count"] == 2


def test_no_active_spec_means_no_name_even_if_a_stale_label_survives(ledger):
    """없는 스펙의 이름을 그리는 것이 더 큰 거짓말이다."""
    section = _autotrade(None, ledger=ledger, label={"key": "user/old", "activated_at": None})
    assert section["active_spec"] is None
    assert section["state"] == "waiting"


def test_a_broken_settings_store_is_an_error_section(ledger):
    from swing_trader.cockpit.read_model import build_autotrade_section

    section = build_autotrade_section(
        BrokenAutotradeStore(), ledger, now=NOW, as_of=AS_OF, scheduler_running=True
    )
    assert section["status"] == STATUS_ERROR
    assert section["state"] is None


@pytest.mark.parametrize(
    ("now", "expected_name", "expected_day"),
    [
        (datetime(2026, 8, 19, 8, 0, tzinfo=KST), "발주", date(2026, 8, 19)),
        (datetime(2026, 8, 19, 10, 0, tzinfo=KST), "발굴", date(2026, 8, 19)),
        (datetime(2026, 8, 19, 16, 0, tzinfo=KST), "발주", date(2026, 8, 20)),
        # 금요일 장 마감 후 → 다음 잡은 월요일 발주
        (datetime(2026, 8, 21, 16, 0, tzinfo=KST), "발주", date(2026, 8, 24)),
    ],
)
def test_next_job_skips_weekends(now, expected_name, expected_day):
    job = next_job_after(now)
    assert job["name"] == expected_name
    assert datetime.fromisoformat(job["at"]).date() == expected_day


# ── 최상위: "아직 조회한 적 없음" ───────────────────────────────────────────


def _today(snapshot, settings, ledger, *, spec=None, scheduler_running=True):
    return build_today(
        now=NOW,
        snapshot=snapshot,
        autotrade_store=FakeAutotradeStore(spec),
        ledger=ledger,
        cockpit_store=CockpitStore(settings),
        scheduler_running=scheduler_running,
    )


def test_a_never_refreshed_cockpit_says_so_instead_of_showing_zeros(settings, ledger):
    payload = _today(None, settings, ledger)
    assert payload["status"] == TOP_NEVER_REFRESHED
    assert payload["as_of"] is None
    assert payload["account"]["status"] == STATUS_UNKNOWN
    assert payload["account"]["cash"] is None  # 0원이 아니다
    assert payload["positions"]["status"] == STATUS_UNKNOWN
    assert "조회한 적이 없습니다" in payload["account"]["message"]


def test_unknown_is_not_error(settings, ledger):
    """"아직 안 봤다"와 "보려다 실패했다"는 다른 말이다."""
    payload = _today(None, settings, ledger)
    assert payload["account"]["status"] != STATUS_ERROR
    assert payload["account"]["error"] is None


def test_local_sections_still_answer_without_a_snapshot(settings, ledger):
    """스냅샷이 없어도 원장·상태는 지금 값을 안다 — 부분 성공."""
    payload = _today(None, settings, ledger)
    assert payload["orders_today"]["status"] == STATUS_OK
    assert payload["autotrade"]["status"] == STATUS_OK
    assert payload["alerts"]["status"] == STATUS_OK


def test_every_section_carries_its_own_status_and_as_of(settings, ledger):
    payload = _today(None, settings, ledger)
    for key in ("account", "positions", "orders_today", "autotrade", "market_gate", "alerts"):
        assert "status" in payload[key], key
        assert "as_of" in payload[key], key


def test_a_snapshot_is_reported_with_the_time_it_was_taken(settings, ledger):
    snapshot = build_snapshot(
        now=NOW,
        trade_client=FakeTradeClient(),
        data_source=FakeDataSource(),
        active_spec=paper_spec(),
    )
    payload = _today(snapshot, settings, ledger)
    assert payload["status"] == TOP_OK
    assert payload["as_of"] == NOW.isoformat()
    assert payload["account"]["as_of"] == NOW.isoformat()
    # 로컬 섹션은 **지금** 값이라 기준 시각이 따로다
    assert payload["orders_today"]["as_of"] == NOW.isoformat()


def test_one_broken_section_does_not_take_down_the_others():
    """부분 성공 — 계좌 조회가 죽어도 시황 게이트는 값이 남는다."""
    snapshot = build_snapshot(
        now=NOW,
        trade_client=BrokenTradeClient(),
        data_source=FakeDataSource(index_closes=[100, 100, 100, 120]),
        active_spec=with_market_gate(paper_spec(), index="KOSPI", ma_period=3),
    )
    assert snapshot["account"]["status"] == STATUS_ERROR
    assert snapshot["positions"]["status"] == STATUS_ERROR
    assert snapshot["market_gate"]["status"] == STATUS_OK
    assert snapshot["market_gate"]["open"] is True


def test_alerts_are_listed_newest_first(settings, ledger):
    store = CockpitStore(settings)
    store.add_alert("info", "첫 번째")
    store.add_alert("error", "두 번째")
    payload = _today(None, settings, ledger)
    assert [a["message"] for a in payload["alerts"]["items"]] == ["두 번째", "첫 번째"]
    assert payload["alerts"]["items"][0]["level"] == "error"
