"""TradeNode — Phase 2 3모드 메타노드 (ADR 0005/0006).

mode=실운영은 Phase 2 코드경로 0(즉시 거부, ADR 0006). 실테스트는
sub_runner 발굴→상위1→모의주문→체결조회. 실 모의주문은 HITL —
여기선 fake trade client로 메커니즘만 검증.
"""

from __future__ import annotations

from datetime import date

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.trade import TradeNode, TradeParams


class _SubRunner:
    def __init__(self, rows, terminal_id="t"):
        self._rows = rows
        self._terminal_id = terminal_id
        self.calls: list = []

    def run_at(self, reference_time):
        from swing_trader.nodes import PipelineResult

        self.calls.append(reference_time)
        return PipelineResult(
            node_results={self._terminal_id: self._rows},
            terminal_node_ids=[self._terminal_id],
        )


class _FakeLedger:
    """PaperLedger 공개 인터페이스 미러(in-memory). 결정적 단위 테스트용
    — 실 SQLite 영속은 tests/autotrade/test_ledger.py가 담당."""

    def __init__(self):
        self._orders: set = set()  # {(iso_date, ticker)}
        self._days: set = set()    # {iso_date}
        self.recorded: list = []

    def was_ordered(self, trade_date, ticker) -> bool:
        return (trade_date.isoformat(), ticker) in self._orders

    def record_order(self, trade_date, ticker, side, qty, no, status) -> None:
        self._orders.add((trade_date.isoformat(), ticker))
        self.recorded.append((trade_date.isoformat(), ticker, side, status))

    def is_trade_day_processed(self, trade_date) -> bool:
        return trade_date.isoformat() in self._days

    def mark_trade_day_processed(self, trade_date) -> None:
        self._days.add(trade_date.isoformat())


def test_live_mode_is_hard_blocked_no_code_path():
    # ADR 0006: 실운영(실계좌)은 Phase 2 범위 밖 — 즉시 거부, 주문 0.
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19))
    node = TradeNode(TradeParams(mode="실운영", order_qty=1))
    with pytest.raises(NodeContractError) as e:
        node.run_meta(sub, ctx)
    assert "실운영" in str(e.value)
    assert sub.calls == []  # 발굴조차 안 함 (코드경로 0)


class _FakeTradeClient:
    def __init__(self, held=None, orders_today=None):
        self.orders: list = []
        self._held = held or []
        self._orders_today = set(orders_today or ())
        self.balance_calls = 0

    def inquire_balance(self):
        self.balance_calls += 1
        return self._held

    def has_order_today(self, ticker) -> bool:
        return ticker in self._orders_today

    def order_cash_buy(self, ticker, qty):
        self.orders.append((ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": "0009999999"}}

    def inquire_order_fill(self, order_no):
        return {
            "order_no": order_no,
            "filled_qty": 2,
            "avg_price": 70150.0,
            "status": "filled",
        }


def test_paper_mode_buys_top1_and_reports_fill():
    # 실테스트: 발굴 결과 상위 1종목(sort_by_column desc)을 모의 시장가
    # 매수 → 체결조회 → 결과 DataFrame 1행.
    rows = [
        {"ticker": "000660", "score_x": 10.0},
        {"ticker": "005930", "score_x": 99.0},  # 최고점 → 선택
        {"ticker": "035420", "score_x": 50.0},
    ]
    sub = _SubRunner(rows)
    tc = _FakeTradeClient()
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, ledger=_FakeLedger()
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=2, sort_by_column="score_x")
    )
    out = node.run_meta(sub, ctx)

    assert sub.calls == [date(2026, 5, 19)]          # 발굴 1회 (오늘)
    assert tc.orders == [("005930", 2)]              # 상위1 시장가 매수
    assert len(out) == 1
    r = out.iloc[0]
    assert r["ticker"] == "005930"
    assert r["ordered_qty"] == 2
    assert r["filled_qty"] == 2
    assert r["avg_price"] == 70150.0
    assert r["order_no"] == "0009999999"
    assert r["status"] == "filled"


def test_paper_mode_requires_trade_client():
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19))  # trade_client 없음
    node = TradeNode(TradeParams(mode="실테스트", order_qty=1))
    with pytest.raises(NodeContractError):
        node.run_meta(sub, ctx)


def test_paper_mode_marks_trade_day_and_skips_on_rerun():
    # Q4: 완주한 실행이 끝에 거래일 마킹 → 같은 거래일 재실행은 전체
    # fast skip(불필요한 KIS/발굴 0). 마커는 관측·최적화(안전장치 아님).
    led = _FakeLedger()
    rows = [{"ticker": "005930", "score_x": 9.0}]
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=1, sort_by_column="score_x")
    )

    tc1 = _FakeTradeClient()
    out1 = node.run_meta(
        _SubRunner(rows),
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc1, ledger=led
        ),
    )
    assert len(out1) == 1  # 첫 실행: 진입 1행
    assert led.is_trade_day_processed(date(2026, 5, 19)) is True

    tc2 = _FakeTradeClient()
    sub2 = _SubRunner(rows)
    out2 = node.run_meta(
        sub2,
        ExecutionContext(
            reference_time=date(2026, 5, 19), trade_client=tc2, ledger=led
        ),
    )
    assert len(out2) == 0       # 전체 skip
    assert tc2.orders == []     # 주문 0
    assert sub2.calls == []     # 발굴조차 안 함


def test_paper_mode_requires_ledger():
    # S3: 실테스트는 멱등 원장 필수 — trade_client와 대칭(호환 shim 없음,
    # ADR 0005 개정 S3). trade_client는 있고 ledger만 없으면 거부.
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=_FakeTradeClient()
    )  # ledger 없음
    node = TradeNode(TradeParams(mode="실테스트", order_qty=1))
    with pytest.raises(NodeContractError, match="ledger"):
        node.run_meta(sub, ctx)


class _FakeExitTradeClient:
    """S2: 잔고 보유 + 매수/매도/체결조회를 흉내내는 fake."""

    def __init__(self, held, orders_today=None):
        self._held = held
        self._orders_today = set(orders_today or ())
        self.buys: list = []
        self.sells: list = []

    def inquire_balance(self):
        return self._held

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
            "filled_qty": 5 if order_no == "0007777777" else 1,
            "avg_price": 66000.0 if order_no == "0007777777" else 50000.0,
            "status": "filled",
        }


class _BarDS:
    def __init__(self, bars):
        self._bars = bars  # {ticker: dict(open,high,low,close)}

    def get_ohlcv(self, tickers, start, end):
        import pandas as pd

        t = tickers[0]
        if t not in self._bars:
            return pd.DataFrame()
        return pd.DataFrame([{"date": start, **self._bars[t]}])


def test_paper_mode_exits_held_position_on_stop_then_enters():
    # 보유 005930 @70000, stop 5% → stop=66500. 당일 저가 66000이 관통
    # → 청산(매도) 주문 + 청산 행. 이후 발굴 상위1 진입.
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)
    ds = _BarDS(
        {"005930": {"open": 69000.0, "high": 69500.0, "low": 66000.0, "close": 67000.0}}
    )
    sub = _SubRunner([{"ticker": "035420", "score_x": 1.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", order_qty=2,
            sort_by_column="score_x", stop_loss_pct=0.05,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == [("005930", 5)]   # 보유분 청산
    assert tc.buys == [("035420", 2)]    # 발굴 상위1 진입
    actions = list(out["action"])
    assert "청산" in actions and "진입" in actions
    exit_row = out[out["action"] == "청산"].iloc[0]
    assert exit_row["ticker"] == "005930"
    assert exit_row["reason"] == "stop_loss"
    assert exit_row["status"] == "filled"


def test_paper_mode_dedup_skips_already_ordered_exit():
    # S3: 로컬 원장에 (오늘,005930) 청산 의도가 이미 있으면(직전 실행/crash)
    # stop 발동해도 재발주 0 — 중복주문 방지(ADR 0005 개정 S3).
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "sell", 5, "0007777777", "submitted"
    )
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)
    ds = _BarDS(
        {"005930": {"open": 69000.0, "high": 69500.0, "low": 66000.0, "close": 67000.0}}
    )
    sub = _SubRunner([])  # 진입 후보 없음
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=1, stop_loss_pct=0.05)
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []                 # 이미 주문함 → 재발주 0
    assert list(out["action"]) == []      # 청산 행도 없음


def test_paper_mode_dedup_skips_exit_when_kis_has_order_today():
    # S3 crash 안전망: 로컬 원장은 비었지만(기록 전 crash) KIS 당일 ccld에
    # 그 종목 주문이 있으면 재발주 0 (was_ordered ∪ has_order_today OR).
    led = _FakeLedger()  # 비어 있음
    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held, orders_today={"005930"})
    ds = _BarDS(
        {"005930": {"open": 69000.0, "high": 69500.0, "low": 66000.0, "close": 67000.0}}
    )
    sub = _SubRunner([])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=1, stop_loss_pct=0.05)
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []
    assert list(out["action"]) == []


def test_paper_mode_no_exit_rules_skips_exit_but_inquires_balance_for_entry():
    # S3: 청산 규칙 없으면 청산 단계 skip(매도 0). 단 진입이 KIS 보유분을
    # select_entries로 배제해야 하므로 잔고는 조회된다 — S2의 "skip balance"
    # 동작은 S3에서 의도적으로 바뀜(grill Q2 / ADR 0005 개정 S3).
    tc = _FakeTradeClient(held=[])  # 보유 없음
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        ledger=_FakeLedger(),
    )
    node = TradeNode(TradeParams(mode="실테스트", order_qty=1))
    out = node.run_meta(sub, ctx)
    assert list(out["action"]) == ["진입"]   # 청산 없음, 진입만
    assert tc.balance_calls == 1             # 진입 배제용 잔고 1회 조회


def test_paper_mode_entry_excludes_kis_held_via_shared_engine():
    # S3: 진입 선택이 공유 select_entries(exclude=KIS 보유분)로 라우팅 —
    # 보유 종목은 재매수 안 함(S2 _enter_top1 생짜 top1 드리프트 제거).
    tc = _FakeTradeClient(
        held=[{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    )
    rows = [
        {"ticker": "005930", "score_x": 99.0},  # 최고점이나 보유 → 배제
        {"ticker": "035420", "score_x": 50.0},  # 차순위 → 선택
        {"ticker": "000660", "score_x": 10.0},
    ]
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc,
        ledger=_FakeLedger(),
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=2, sort_by_column="score_x")
    )
    out = node.run_meta(_SubRunner(rows), ctx)

    assert tc.orders == [("035420", 2)]   # 보유 배제 → 차순위 매수
    r = out.iloc[0]
    assert r["ticker"] == "035420" and r["action"] == "진입"


def test_paper_mode_crash_midrun_reruns_and_self_heals():
    # 자가치유(ADR 0005 개정 S3 / CONTEXT): 직전 실행이 005930 청산 제출
    # (원장 기록) 후 진입 전 crash → 거래일 미마킹. 재실행: dedup이 중복
    # 청산 0, 미완 진입은 완료, 거래일 마킹으로 수렴.
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "sell", 5, "0007777777", "submitted"
    )
    assert led.is_trade_day_processed(date(2026, 5, 19)) is False  # crash<mark

    held = [{"ticker": "005930", "qty": 5, "avg_price": 70000.0}]
    tc = _FakeExitTradeClient(held)  # KIS는 아직 보유로 보임
    ds = _BarDS(
        {"005930": {"open": 69000.0, "high": 69500.0, "low": 66000.0, "close": 67000.0}}
    )
    sub = _SubRunner([{"ticker": "035420", "score_x": 1.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds,
        ledger=led,
    )
    node = TradeNode(
        TradeParams(
            mode="실테스트", order_qty=2,
            sort_by_column="score_x", stop_loss_pct=0.05,
        )
    )
    out = node.run_meta(sub, ctx)

    assert tc.sells == []                       # 중복 청산 0 (dedup)
    assert tc.buys == [("035420", 2)]           # 미완 진입 완료
    assert list(out["action"]) == ["진입"]
    assert led.is_trade_day_processed(date(2026, 5, 19)) is True  # 수렴


class _RejectingTradeClient:
    """진입 주문이 KIS에 거부되는(rt_cd!=0 → DataSourceError) fake."""

    def __init__(self):
        self.buy_calls = 0

    def inquire_balance(self):
        return []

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
    # ADR 0005 개정 S3: 주문 거부는 가정 체결 0·재시도 0·은폐 0 —
    # status로 표면화하고 원장에 기록(다음 실행 dedup이 재발주 차단).
    led = _FakeLedger()
    tc = _RejectingTradeClient()
    sub = _SubRunner([{"ticker": "005930", "score_x": 9.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, ledger=led
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=1, sort_by_column="score_x")
    )
    out = node.run_meta(sub, ctx)  # 예외로 죽지 않고 거부를 표면화

    assert tc.buy_calls == 1                       # 재시도 0
    r = out.iloc[0]
    assert r["ticker"] == "005930"
    assert r["status"] == "rejected"               # 가정 체결 아님
    assert r["filled_qty"] == 0
    # 거부도 기록 → 같은 (거래일,종목) 재발주 차단(은폐/재시도 0)
    assert led.was_ordered(date(2026, 5, 19), "005930") is True


def test_paper_mode_dedup_skips_already_ordered_entry():
    # 진입 측 dedup — (오늘,005930) 이미 주문했으면 재발주 0.
    led = _FakeLedger()
    led.record_order(
        date(2026, 5, 19), "005930", "buy", 1, "0009999999", "submitted"
    )
    tc = _FakeTradeClient(held=[])
    sub = _SubRunner([{"ticker": "005930", "score_x": 9.0}])
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 19), trade_client=tc, ledger=led
    )
    node = TradeNode(
        TradeParams(mode="실테스트", order_qty=1, sort_by_column="score_x")
    )
    out = node.run_meta(sub, ctx)

    assert tc.orders == []              # 이미 진입 주문함 → 재발주 0
    assert list(out["action"]) == []


class _BtDS:
    """sim 어댑터가 쓰는 business_days/ohlcv/names만 응답하는 fake."""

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

    def run_at(self, t):
        from swing_trader.nodes import PipelineResult

        self.calls.append(t)
        return PipelineResult(
            node_results={"x": [{"ticker": "005930", "score_v": 1.0}]},
            terminal_node_ids=["x"],
        )


def test_backtest_mode_runs_via_shared_sim_engine():
    # S2: BacktestNode 삭제·일원화(ADR 0005) — Trade(mode=백테스트)가 공유
    # sim 어댑터를 구동해 거래내역을 낸다. 백테스트 시뮬 결과 전수 검증·
    # 비트-동일 회귀는 tests/nodes/library/test_backtest.py가 담당(충실 이관).
    common = dict(
        start_date=date(2026, 5, 11),
        end_date=date(2026, 5, 13),
        max_positions=1,
        hold_days=1,
        sort_by_column="score_v",
    )
    ctx = ExecutionContext(
        reference_time=date(2026, 5, 13), data_source=_BtDS()
    )
    out_tr = TradeNode(
        TradeParams(mode="백테스트", **common)
    ).run_meta(_BtSub(), ctx)

    assert len(out_tr) > 0  # 공유 엔진이 실제 거래를 산출
