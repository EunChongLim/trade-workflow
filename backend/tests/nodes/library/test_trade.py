"""TradeNode — Phase 2 3모드 메타노드 (ADR 0005/0006).

mode=실운영은 Phase 2 코드경로 0(즉시 거부, ADR 0006). 실테스트는
sub_runner 발굴→공유 select_entries→KIS 잔고+D종가+decide_qty로
수량 자동 산출→모의 시장가 매수→체결조회. ADR 0005 §sizing
(2026-05-20): order_qty 제거, 백테스트와 동형 sizing 정책 공유.
"""

from __future__ import annotations

from datetime import date

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.trade import TradeNode, TradeParams


# 공통 단가 = 100,000원, max_positions=5 → 할당 200,000 / 단가 100,000 = 2주
# (수수료 0). 테스트 의도 = 2주가 자동 산출됨을 검증.
_DEFAULT_EQUITY = 1_000_000.0
_DEFAULT_CASH = 1_000_000.0
_DEFAULT_PRICE = 100_000.0
_EXPECTED_QTY = 2

# 실테스트는 "청산 규칙 최소 1개"가 계약이다 (TradeParams — 없으면 매도 경로가
# 한 번도 돌지 않아 사기만 하는 봇이 된다). 청산을 검증하지 않는 테스트는
# **절대 발동하지 않는** 익절선(+900%)을 넣어 진입 경로 단언을 그대로 둔다.
_NO_OP_EXIT = {"take_profit_pct": 9.0}


class _SubRunner:
    def __init__(self, rows, terminal_id="t", roles=()):
        self._rows = rows
        self._terminal_id = terminal_id
        self._roles = set(roles)
        self.calls: list = []

    def has_role(self, role):
        # 기본은 발굴만 배선 — 실테스트가 실제로 실행하는 유일한 역할.
        return role in self._roles

    def run_at(self, reference_time):
        from swing_trader.nodes import PipelineResult

        self.calls.append(reference_time)
        return PipelineResult(
            node_results={self._terminal_id: self._rows},
            terminal_node_ids=[self._terminal_id],
        )


class _FakeLedger:
    """PaperLedger 공개 인터페이스 미러(in-memory). 결정적 단위 테스트용."""

    def __init__(self):
        self._orders: set = set()
        self._pending: set = set()
        self._days: set = set()
        self.recorded: list = []
        self.planned: list = []

    def was_ordered(self, trade_date, ticker) -> bool:
        return (trade_date.isoformat(), ticker) in self._orders

    def has_open_intent(self, ticker) -> bool:
        return any(t == ticker for _, t in self._pending)

    def record_pending_intent(
        self, trade_date, ticker, side, qty, *, reason="",
        plan_price=None, size_multiplier=None, max_positions=None,
        commission_pct=None,
    ) -> None:
        self._orders.add((trade_date.isoformat(), ticker))
        self._pending.add((trade_date.isoformat(), ticker))
        self.planned.append(
            {
                "trade_date": trade_date.isoformat(),
                "ticker": ticker,
                "side": side,
                "qty": qty,
                "reason": reason,
                "plan_price": plan_price,
                "size_multiplier": size_multiplier,
                "max_positions": max_positions,
                "commission_pct": commission_pct,
            }
        )

    def record_order(self, trade_date, ticker, side, qty, no, status) -> None:
        self._orders.add((trade_date.isoformat(), ticker))
        self.recorded.append((trade_date.isoformat(), ticker, side, status))

    def is_trade_day_processed(self, trade_date) -> bool:
        return trade_date.isoformat() in self._days

    def mark_trade_day_processed(self, trade_date) -> None:
        self._days.add(trade_date.isoformat())


def _make_ohlcv_ds(tickers_with_close: dict[str, float], bars: dict | None = None):
    """발굴 종목에 D 종가 + (옵션) 청산용 일봉을 응답하는 fake DataSource."""

    class _DS:
        def get_ohlcv(self, tickers, s, e):
            import pandas as pd

            t = tickers[0]
            # 청산용 바가 우선 (개별 OHLCV 제공)
            if bars and t in bars:
                b = bars[t]
                return pd.DataFrame([{"date": s, "ticker": t, **b}])
            # sizing용 D 종가 (단순 close 1행)
            if t in tickers_with_close:
                return pd.DataFrame(
                    [
                        {
                            "date": s,
                            "ticker": t,
                            "open": tickers_with_close[t],
                            "high": tickers_with_close[t],
                            "low": tickers_with_close[t],
                            "close": tickers_with_close[t],
                        }
                    ]
                )
            return pd.DataFrame()

    return _DS()


class _FakeTradeClient:
    def __init__(
        self,
        held=None,
        orders_today=None,
        cash: float = _DEFAULT_CASH,
        equity: float = _DEFAULT_EQUITY,
    ):
        self.orders: list = []
        self._held = held or []
        self._orders_today = set(orders_today or ())
        self.balance_calls = 0
        self._cash = cash
        self._equity = equity

    def inquire_balance(self):
        self.balance_calls += 1
        return self._held

    def inquire_cash_balance(self):
        return {"cash": self._cash, "equity": self._equity}

    def has_order_today(self, ticker) -> bool:
        return ticker in self._orders_today

    def order_cash_buy(self, ticker, qty):
        self.orders.append((ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": "0009999999"}}

    def inquire_order_fill(self, order_no):
        return {
            "order_no": order_no,
            "filled_qty": _EXPECTED_QTY,
            "avg_price": _DEFAULT_PRICE,
            "status": "filled",
        }


def test_live_mode_is_hard_blocked_no_code_path():
    # ADR 0006: 실운영(실계좌)은 Phase 2 범위 밖 — 즉시 거부, 주문 0.
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19))
    node = TradeNode(TradeParams(mode="실운영"))
    with pytest.raises(NodeContractError) as e:
        node.run_meta(sub, ctx)
    assert "실운영" in str(e.value)
    assert sub.calls == []  # 발굴조차 안 함 (코드경로 0)


def test_paper_mode_buys_top1_and_reports_fill():
    # 실테스트: 발굴 상위(sort_by_column desc) 1종목을 자동 sizing(decide_qty)
    # 으로 매수 → 체결조회 → 결과 1행. max_positions=5 → 할당 200,000 /
    # 단가 100,000 = 2주.
    rows = [
        {"ticker": "000660", "score_x": 10.0},
        {"ticker": "005930", "score_x": 99.0},  # 최고점 → 선택
        {"ticker": "035420", "score_x": 50.0},
    ]
    sub = _SubRunner(rows)
    tc = _FakeTradeClient()
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)

    assert sub.calls == [date(2026, 5, 19)]
    # 자동 sizing: 1M/5=200k 할당, 단가 100k → 2주
    assert tc.orders == [("005930", _EXPECTED_QTY)]
    assert len(out) == 1
    r = out.iloc[0]
    assert r["ticker"] == "005930"
    assert r["ordered_qty"] == _EXPECTED_QTY
    assert r["filled_qty"] == _EXPECTED_QTY
    assert r["status"] == "filled"


def test_paper_mode_requires_trade_client():
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19))
    node = TradeNode(TradeParams(mode="실테스트", max_positions=1, **_NO_OP_EXIT))
    with pytest.raises(NodeContractError):
        node.run_meta(sub, ctx)


def test_paper_mode_marks_trade_day_and_skips_on_rerun():
    led = _FakeLedger()
    rows = [{"ticker": "005930", "score_x": 9.0}]
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )

    tc1 = _FakeTradeClient()
    out1 = node.run_meta(
        _SubRunner(rows),
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc1,
            data_source=ds, ledger=led,
        ),
    )
    assert len(out1) == 1
    assert led.is_trade_day_processed(date(2026, 5, 19)) is True

    tc2 = _FakeTradeClient()
    sub2 = _SubRunner(rows)
    out2 = node.run_meta(
        sub2,
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc2,
            data_source=ds, ledger=led,
        ),
    )
    assert len(out2) == 0
    assert tc2.orders == []
    assert sub2.calls == []


def test_paper_mode_requires_ledger():
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=_FakeTradeClient()
    )
    node = TradeNode(TradeParams(mode="실테스트", max_positions=1, **_NO_OP_EXIT))
    with pytest.raises(NodeContractError, match="ledger"):
        node.run_meta(sub, ctx)


class _FakeExitTradeClient:
    """청산용 — 매수·매도 둘 다 흉내."""

    def __init__(
        self,
        held,
        orders_today=None,
        cash: float = _DEFAULT_CASH,
        equity: float = _DEFAULT_EQUITY,
    ):
        self._held = held
        self._orders_today = set(orders_today or ())
        self.buys: list = []
        self.sells: list = []
        self._cash = cash
        self._equity = equity

    def inquire_balance(self):
        return self._held

    def inquire_cash_balance(self):
        return {"cash": self._cash, "equity": self._equity}

    def has_order_today(self, ticker) -> bool:
        return ticker in self._orders_today

    def order_cash_buy(self, ticker, qty):
        self.buys.append((ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": "0008888888"}}

    def order_cash_sell(self, ticker, qty):
        self.sells.append((ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": "0007777777"}}

    def inquire_order_fill(self, order_no):
        return {
            "order_no": order_no,
            "filled_qty": 5 if order_no == "0007777777" else _EXPECTED_QTY,
            "avg_price": 66000.0 if order_no == "0007777777" else _DEFAULT_PRICE,
            "status": "filled",
        }


def test_paper_mode_exits_held_position_on_stop_then_enters():
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)
    # 005930=청산용 일봉, 035420=발굴+sizing용 D 종가
    ds = _make_ohlcv_ds(
        {"035420": _DEFAULT_PRICE},
        bars={
            "005930": {
                "open": 69000.0, "high": 69500.0,
                "low": 66000.0, "close": 67000.0,
            }
        },
    )
    sub = _SubRunner([{"ticker": "035420", "score_x": 1.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5,
            sort_by_column="score_x", stop_loss_pct=0.05,
            commission_pct=0.0,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == [("005930", 5)]
    assert tc.buys == [("035420", _EXPECTED_QTY)]
    actions = list(out["action"])
    assert "청산" in actions and "진입" in actions


def test_paper_mode_dedup_skips_already_ordered_exit():
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "sell", 5, "0007777777", "submitted"
    )
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)
    ds = _make_ohlcv_ds(
        {},
        bars={
            "005930": {
                "open": 69000.0, "high": 69500.0,
                "low": 66000.0, "close": 67000.0,
            }
        },
    )
    sub = _SubRunner([])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=1, stop_loss_pct=0.05)
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []
    assert list(out["action"]) == []


def test_paper_mode_dedup_skips_exit_when_kis_has_order_today():
    led = _FakeLedger()
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held, orders_today={"005930"})
    ds = _make_ohlcv_ds(
        {},
        bars={
            "005930": {
                "open": 69000.0, "high": 69500.0,
                "low": 66000.0, "close": 67000.0,
            }
        },
    )
    sub = _SubRunner([])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=1, stop_loss_pct=0.05)
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []
    assert list(out["action"]) == []


def test_paper_mode_untouched_exit_rule_still_inquires_balance_and_enters():
    # 청산선을 안 건드린 날 = 잔고 1회 조회(청산·진입 공용) + 진입만.
    tc = _FakeTradeClient(held=[])
    sub = _SubRunner([{"ticker": "005930"}])
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=5, commission_pct=0.0, **_NO_OP_EXIT)
    )
    out = node.run_meta(sub, ctx)
    assert list(out["action"]) == ["진입"]
    assert tc.balance_calls == 1


# ===== 청산 경로 필수 (감사 P0 #2 — "절대 팔지 않는 봇" 차단) =====


def test_paper_mode_requires_at_least_one_exit_rule():
    # 청산 규칙이 하나도 없으면 _run_paper의 두 청산 분기가 모두 건너뛰어져
    # **매도 코드가 한 번도 돌지 않는다** — 에러 없이 사기만 하는 봇이 된다.
    with pytest.raises(ValueError, match="청산 규칙 최소 1개"):
        TradeParams(mode="실테스트", max_positions=5)


@pytest.mark.parametrize(
    "rule", [{"stop_loss_pct": 0.05}, {"take_profit_pct": 0.05},
             {"account_stop_pct": 0.10}],
)
def test_paper_mode_accepts_any_single_exit_rule(rule):
    # 세 규칙 각각이 실제 매도 분기를 연다 — 검증과 실행이 같은 조건이어야.
    p = TradeParams(mode="실테스트", max_positions=5, **rule)
    assert p.paper_exit_rules == tuple(rule)


def test_paper_mode_hold_days_alone_is_not_an_exit_rule():
    # 백테스트는 hold_days를 청산 규칙으로 인정하지만 실테스트는 hold_days=None을
    # 하드코딩해 넘긴다(KIS 잔고에 entry_date 없음) — 인정하면 안 판다.
    with pytest.raises(ValueError, match="청산 규칙 최소 1개"):
        TradeParams(mode="실테스트", max_positions=5, hold_days=3)


def test_backtest_mode_still_accepts_hold_days_only():
    # 분석 평면은 그대로 — 실테스트 규칙이 백테스트로 번지지 않는다.
    p = TradeParams(
        mode="백테스트", max_positions=5, hold_days=3,
        start_date=date(2026, 5, 11), end_date=date(2026, 5, 15),
    )
    assert p.hold_days == 3


# ── 프론트 미러 고정 (감사 F-11) ────────────────────────────────────────────
#
# 프론트 `validate.ts`의 `BACKTEST_EXIT_RULE_KEYS`가 이 진리표를 베낀다. 여기가
# 조용히 바뀌면 프론트 게이트는 통과시키고 사용자는 실행 후 422 원문을 보게
# 된다 — 그 드리프트를 이 테스트가 잡는다. 실테스트와 **집합이 다르다**는 것이
# 요점이다: hold_days는 인정, account_stop_pct는 불인정.

_BACKTEST_BASE = dict(
    mode="백테스트",
    max_positions=5,
    start_date=date(2026, 5, 11),
    end_date=date(2026, 5, 15),
)


def test_backtest_mode_requires_at_least_one_exit_rule():
    with pytest.raises(ValueError, match="청산 규칙 최소 1개"):
        TradeParams(**_BACKTEST_BASE)


@pytest.mark.parametrize(
    "rule",
    [{"hold_days": 3}, {"stop_loss_pct": 0.05}, {"take_profit_pct": 0.05}],
)
def test_backtest_exit_rule_keys_are_exactly_these_three(rule):
    assert TradeParams(**_BACKTEST_BASE, **rule) is not None


def test_backtest_mode_does_not_count_account_stop_as_exit_rule():
    # 계좌 차단기는 종목 청산 경로가 아니다 — 실테스트에서는 세지만 여기선 아니다.
    with pytest.raises(ValueError, match="청산 규칙 최소 1개"):
        TradeParams(**_BACKTEST_BASE, account_stop_pct=0.10)


# ===== 실행되지 않는 역할 배선 거부 (감사 P1 #9) =====


@pytest.mark.parametrize("role", ["타점", "퇴출", "청산"])
def test_paper_mode_refuses_spec_with_unrun_role_wiring(role):
    # 실테스트는 sub_runner.run_at(발굴)만 실행한다 — 배선된 타점/퇴출/청산은
    # 조용히 무시돼 "검증한 것과 다른 전략"이 계좌에서 돈다. 주문 직전에 거부.
    sub = _SubRunner([{"ticker": "005930"}], roles=("발굴", role))
    tc = _FakeTradeClient()
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=_make_ohlcv_ds({"005930": _DEFAULT_PRICE}),
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=5, **_NO_OP_EXIT)
    )
    with pytest.raises(NodeContractError, match=role):
        node.run_meta(sub, ctx)
    assert tc.orders == []  # 발굴조차 안 함 — 주문 0
    assert sub.calls == []


def test_paper_mode_allows_discovery_only_wiring():
    sub = _SubRunner([{"ticker": "005930"}], roles=("발굴",))
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=_FakeTradeClient(),
        data_source=_make_ohlcv_ds({"005930": _DEFAULT_PRICE}),
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=5, **_NO_OP_EXIT)
    )
    assert list(node.run_meta(sub, ctx)["action"]) == ["진입"]


def test_paper_mode_entry_excludes_kis_held_via_shared_engine():
    tc = _FakeTradeClient(
        held=[{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    )
    rows = [
        {"ticker": "005930", "score_x": 99.0},  # 보유 → 배제
        {"ticker": "035420", "score_x": 50.0},  # 차순위 → 선택
        {"ticker": "000660", "score_x": 10.0},
    ]
    ds = _make_ohlcv_ds({"035420": _DEFAULT_PRICE})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(_SubRunner(rows), ctx)

    assert tc.orders == [("035420", _EXPECTED_QTY)]
    r = out.iloc[0]
    assert r["ticker"] == "035420" and r["action"] == "진입"


def test_paper_mode_crash_midrun_reruns_and_self_heals():
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "sell", 5, "0007777777", "submitted"
    )
    assert led.is_trade_day_processed(date(2026, 5, 19)) is False

    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)
    ds = _make_ohlcv_ds(
        {"035420": _DEFAULT_PRICE},
        bars={
            "005930": {
                "open": 69000.0, "high": 69500.0,
                "low": 66000.0, "close": 67000.0,
            }
        },
    )
    sub = _SubRunner([{"ticker": "035420", "score_x": 1.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5,
            sort_by_column="score_x", stop_loss_pct=0.05,
            commission_pct=0.0,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []
    assert tc.buys == [("035420", _EXPECTED_QTY)]
    assert list(out["action"]) == ["진입"]
    assert led.is_trade_day_processed(date(2026, 5, 19)) is True


class _RejectingTradeClient:
    def __init__(self):
        self.buy_calls = 0

    def inquire_balance(self):
        return []

    def inquire_cash_balance(self):
        return {"cash": _DEFAULT_CASH, "equity": _DEFAULT_EQUITY}

    def has_order_today(self, ticker) -> bool:
        return False

    def order_cash_buy(self, ticker, qty):
        self.buy_calls += 1
        raise DataSourceError(
            source="kis-trade",
            query="order",
            cause=RuntimeError("APBK0013 주문가능금액 부족"),
        )


def test_paper_mode_records_rejected_order_without_assumed_fill_or_retry():
    led = _FakeLedger()
    tc = _RejectingTradeClient()
    sub = _SubRunner([{"ticker": "005930", "score_x": 9.0}])
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=led,
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.buy_calls == 1
    r = out.iloc[0]
    assert r["ticker"] == "005930"
    assert r["status"] == "rejected"
    assert r["filled_qty"] == 0
    assert led.was_ordered(date(2026, 5, 19), "005930") is True


def test_paper_mode_dedup_skips_already_ordered_entry():
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "buy", 1, "0009999999", "submitted"
    )
    tc = _FakeTradeClient(held=[])
    sub = _SubRunner([{"ticker": "005930", "score_x": 9.0}])
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=led,
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.orders == []
    assert list(out["action"]) == []


# ===== 새 sizing 동작 (ADR 0005 §sizing) =====


def test_paper_mode_sizing_auto_from_kis_balance_and_d_close():
    # equity 2M / max_positions=10 → 200k 할당; 단가 50k (수수료 0) → 4주
    tc = _FakeTradeClient(cash=2_000_000.0, equity=2_000_000.0)
    sub = _SubRunner([{"ticker": "005930", "score_x": 1.0}])
    ds = _make_ohlcv_ds({"005930": 50_000.0})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=10,
            sort_by_column="score_x", commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)
    assert tc.orders == [("005930", 4)]
    assert out.iloc[0]["ordered_qty"] == 4


def test_paper_mode_sizing_zero_qty_surfaces_insufficient_cash():
    # equity 100k / max_positions=10 → 10k 할당; 단가 50k → 0주 → skip + 표면화
    tc = _FakeTradeClient(cash=100_000.0, equity=100_000.0)
    sub = _SubRunner([{"ticker": "005930", "score_x": 1.0}])
    ds = _make_ohlcv_ds({"005930": 50_000.0})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=10,
            sort_by_column="score_x", commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)
    assert tc.orders == []  # 발주 0
    r = out.iloc[0]
    assert r["action"] == "진입_skip"
    assert r["status"] == "insufficient_cash"
    assert r["ordered_qty"] == 0


def test_paper_mode_sizing_applies_weight_multiplier():
    # equity 2M / max_positions=10 → 200k 할당. weight_size=2.0 → 400k; 단가 50k → 8주
    # (발굴 sub-pipeline의 비중 배율 노드가 weight_size 운반 — ADR 0008 슬라이스 4)
    tc = _FakeTradeClient(cash=2_000_000.0, equity=2_000_000.0)
    sub = _SubRunner([{"ticker": "005930", "score_x": 1.0, "weight_size": 2.0}])
    ds = _make_ohlcv_ds({"005930": 50_000.0})
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=10,
            sort_by_column="score_x", commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(sub, ctx)
    assert tc.orders == [("005930", 8)]
    assert out.iloc[0]["ordered_qty"] == 8


def test_paper_mode_account_breaker_sells_when_loss_exceeds_account_pct():
    # 보유 005930 avg 70,000 × 10주, 종가 60,000 → 손실 100,000.
    # KIS equity 800,000. 100,000/800,000 = 0.125 ≥ 0.10 → 차단기 시장가 청산.
    held = [{"ticker": "005930", "qty": 10, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held, cash=200_000.0, equity=800_000.0)
    ds = _make_ohlcv_ds(
        {"035420": _DEFAULT_PRICE},
        bars={
            "005930": {
                "open": 61000.0, "high": 61500.0,
                "low": 59000.0, "close": 60000.0,
            }
        },
    )
    sub = _SubRunner([{"ticker": "035420", "score_x": 1.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        data_source=ds, ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            account_stop_pct=0.10, commission_pct=0.0,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == [("005930", 10)]
    assert "account_block" in list(out["reason"])


def test_paper_mode_validates_max_positions_required():
    # ADR 0005 §sizing: 실테스트도 max_positions 필수 (자본 균등 분할 입력)
    with pytest.raises(ValueError, match="max_positions"):
        TradeParams(mode="실테스트")


# ===== Backtest 위임 (mode=백테스트) =====


class _BtDS:
    _BDAYS = [date(2026, 5, d) for d in (11, 12, 13, 14, 15)]

    def get_business_days(self, s, e):
        return [d for d in self._BDAYS if s <= d <= e]

    def get_ohlcv(self, tickers, s, e):
        import pandas as pd

        if "005930" not in tickers:
            return pd.DataFrame()
        df = pd.DataFrame(
            [
                {
                    "ticker": "005930", "date": pd.Timestamp(d),
                    "open": 100.0, "high": 120.0, "low": 90.0,
                    "close": 110.0, "volume": 1000,
                }
                for d in self._BDAYS
            ]
        )
        m = (df["date"] >= pd.Timestamp(s)) & (df["date"] <= pd.Timestamp(e))
        return df[m].reset_index(drop=True)

    def get_ticker_names(self, tickers):
        import pandas as pd

        return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])


class _BtSub:
    def __init__(self):
        self.calls: list = []

    def has_role(self, role):
        return role == "발굴"

    def run_at(self, reference_time):
        from swing_trader.nodes import PipelineResult

        self.calls.append(reference_time)
        return PipelineResult(
            node_results={"t": [{"ticker": "005930"}]},
            terminal_node_ids=["t"],
        )

    def run_role_at(self, role, reference_time, *, watchlist=None, positions=None):
        return self.run_at(reference_time)


def test_backtest_mode_delegates_to_sim_adapter():
    sub = _BtSub()
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), data_source=_BtDS()
    )
    node = TradeNode(
        TradeParams(
            mode="백테스트",
            start_date=date(2026, 5, 11),
            end_date=date(2026, 5, 14),
            max_positions=1,
            hold_days=2,
        )
    )
    out = node.run_meta(sub, ctx)
    assert sub.calls  # 발굴 호출됨
    # sim 어댑터가 trades DataFrame 반환 (구체 컬럼은 sim_adapter 테스트가 권위)
    assert hasattr(out, "columns")


def test_trade_params_schema_carries_group_hints():
    """UI 점진적 공개용 그룹 힌트 — [백테스트] 설명 접두어를 스키마 데이터로 승격.

    ParameterPanel이 현재 mode와 무관한 그룹을 접는 근거 데이터
    (.scratch/streamsets-ux/issues/04, StreamSets 중재 3번 영역 축소 이식).
    """
    from swing_trader.nodes.library.trade import TradeParams

    props = TradeParams.model_json_schema()["properties"]
    backtest_only = {
        "start_date", "end_date", "interval", "entry_rule", "entry_limit_pct",
        "hold_days", "initial_capital", "compounding", "tax_pct",
    }
    for f in backtest_only:
        assert props[f].get("group") == "백테스트", f
    assert props["block_readd_same_day"].get("group") == "실험"
    # 공통 파라미터는 그룹 없음 — 항상 펼쳐진 본문
    assert "group" not in props["mode"]
    assert "group" not in props["commission_pct"]


# ── 발굴/발주 분리: defer_orders (ADR 0005 개정 2026-08-18) ──


def test_defer_orders_plans_entry_without_touching_the_account():
    # 무인 발굴 잡(15:40)은 확정 일봉으로 판정만 한다 — 시장가 주문은
    # 정규장(~15:30) 안에서만 낼 수 있어 이 시각에 나갈 수 없기 때문이다.
    rows = [{"ticker": "005930", "score_x": 9.0, "weight_size": 1.0}]
    sub = _SubRunner(rows)
    tc = _FakeTradeClient()
    led = _FakeLedger()
    ds = _make_ohlcv_ds({"005930": _DEFAULT_PRICE})
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(
        sub,
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
            ledger=led, defer_orders=True,
        ),
    )

    assert tc.orders == []  # **발주 0건**
    assert out.iloc[0]["status"] == "pending"  # "냈다"가 아니라 "내기로 했다"
    assert out.iloc[0]["ordered_qty"] == _EXPECTED_QTY
    (plan,) = led.planned
    assert plan["ticker"] == "005930" and plan["side"] == "buy"
    assert plan["qty"] == _EXPECTED_QTY
    # 발주 잡이 D+1 시가로 재사이징하려면 사이징 계약이 함께 실려야 한다
    assert plan["plan_price"] == _DEFAULT_PRICE
    assert plan["max_positions"] == 5 and plan["commission_pct"] == 0.0
    assert plan["size_multiplier"] == 1.0
    # 거래일은 그대로 완주 마킹 — 발굴은 끝났다
    assert led.is_trade_day_processed(date(2026, 5, 19)) is True


def test_defer_orders_plans_exit_with_reason():
    # 청산도 의도로 적힌다. 사유가 함께 남아야 "왜 팔았나"에 답할 수 있다.
    tc = _FakeExitTradeClient(
        [{"ticker": "005930", "qty": 3, "avg_price": 100_000.0}]
    )
    led = _FakeLedger()
    ds = _make_ohlcv_ds(
        {},
        bars={
            "005930": {
                "open": 90_000.0, "high": 91_000.0,
                "low": 80_000.0, "close": 85_000.0,
            }
        },
    )
    node = TradeNode(
        TradeParams(mode="실테스트", max_positions=5, stop_loss_pct=0.05)
    )
    out = node.run_meta(
        _SubRunner([]),
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
            ledger=led, defer_orders=True,
        ),
    )

    assert tc.sells == [] and tc.buys == []
    assert out.iloc[0]["status"] == "pending"
    assert out.iloc[0]["reason"] == "stop_loss"
    (plan,) = led.planned
    assert plan["side"] == "sell" and plan["qty"] == 3
    assert plan["reason"] == "stop_loss"


def test_unexecuted_intent_blocks_a_second_intent_for_same_ticker():
    # 일 경계를 넘는 새 상태 — 어제 판정했고 아직 안 산 종목은 KIS 잔고에도
    # 당일 ccld에도 없어 기존 dedup 두 겹을 전부 통과한다.
    class _HasOpenIntent(_FakeLedger):
        def has_open_intent(self, ticker):
            return ticker == "005930"

    tc = _FakeTradeClient()
    led = _HasOpenIntent()
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(
        _SubRunner([{"ticker": "005930", "score_x": 9.0}]),
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc,
            data_source=_make_ohlcv_ds({"005930": _DEFAULT_PRICE}),
            ledger=led, defer_orders=True,
        ),
    )
    assert tc.orders == [] and led.planned == [] and len(out) == 0


def test_manual_canvas_run_still_orders_immediately():
    # defer_orders 기본값 False = 예전 동작 그대로(HITL 확인 경로 보존).
    tc = _FakeTradeClient()
    led = _FakeLedger()
    node = TradeNode(
        TradeParams(
            mode="실테스트", max_positions=5, sort_by_column="score_x",
            commission_pct=0.0, **_NO_OP_EXIT,
        )
    )
    out = node.run_meta(
        _SubRunner([{"ticker": "005930", "score_x": 9.0}]),
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc,
            data_source=_make_ohlcv_ds({"005930": _DEFAULT_PRICE}),
            ledger=led,
        ),
    )
    assert tc.orders == [("005930", _EXPECTED_QTY)]
    assert out.iloc[0]["status"] == "filled" and led.planned == []
