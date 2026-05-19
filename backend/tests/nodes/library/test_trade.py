"""TradeNode — Phase 2 3모드 메타노드 (ADR 0005/0006).

mode=실운영은 Phase 2 코드경로 0(즉시 거부, ADR 0006). 실테스트는
sub_runner 발굴→상위1→모의주문→체결조회. 실 모의주문은 HITL —
여기선 fake trade client로 메커니즘만 검증.
"""

from __future__ import annotations

from datetime import date

import pytest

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
    def __init__(self):
        self.orders: list = []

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
    ctx = ExecutionContext(reference_time=date(2026, 5, 19), trade_client=tc)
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


class _FakeExitTradeClient:
    """S2: 잔고 보유 + 매수/매도/체결조회를 흉내내는 fake."""

    def __init__(self, held):
        self._held = held
        self.buys: list = []
        self.sells: list = []

    def inquire_balance(self):
        return self._held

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
        reference_time=date(2026, 5, 19), trade_client=tc, data_source=ds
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


def test_paper_mode_no_exit_rules_skips_balance_inquiry():
    # stop/take 미설정 → 청산 단계 자체를 건너뜀(잔고조회 호출 안 함).
    class _Boom:
        def inquire_balance(self):
            raise AssertionError("청산 단계가 호출되면 안 됨")

        def order_cash_buy(self, ticker, qty):
            return {"rt_cd": "0", "output": {"ODNO": "0001"}}

        def inquire_order_fill(self, order_no):
            return {
                "order_no": order_no, "filled_qty": 1,
                "avg_price": 1.0, "status": "filled",
            }

    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19), trade_client=_Boom())
    node = TradeNode(TradeParams(mode="실테스트", order_qty=1))
    out = node.run_meta(sub, ctx)  # 예외 없이 진입만
    assert list(out["action"]) == ["진입"]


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


def test_backtest_mode_equals_backtest_node_bit_identical():
    # S2: Trade(mode=백테스트)는 BacktestNode와 동일 sim 어댑터를 구동
    # → 같은 시나리오·파라미터에서 결과 DataFrame 비트-동일이어야 한다.
    import pandas as pd

    from swing_trader.nodes.library.backtest import (
        BacktestNode,
        BacktestParams,
    )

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

    out_bt = BacktestNode(BacktestParams(**common)).run_meta(_BtSub(), ctx)
    out_tr = TradeNode(
        TradeParams(mode="백테스트", **common)
    ).run_meta(_BtSub(), ctx)

    assert len(out_tr) > 0  # 실제 거래가 난 시나리오
    pd.testing.assert_frame_equal(
        out_bt.reset_index(drop=True), out_tr.reset_index(drop=True)
    )
