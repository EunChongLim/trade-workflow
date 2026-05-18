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


def test_backtest_mode_defers_to_existing_backtest_node_s2():
    # S1 경계: 백테스트 통합(흡수)은 S2. 그 전까지 기존 Backtest 노드
    # 사용을 명확히 안내(raw NotImplementedError 아님).
    sub = _SubRunner([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2026, 5, 19))
    node = TradeNode(TradeParams(mode="백테스트"))
    with pytest.raises(NodeContractError) as e:
        node.run_meta(sub, ctx)
    msg = str(e.value)
    assert "Backtest" in msg and "S2" in msg
    assert sub.calls == []
