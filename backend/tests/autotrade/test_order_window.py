"""장 시간 밖 발주 금지 가드 (감사 P0 #1 최소 방어).

결정적: 주입 now + fake trade client. KIS 호출 0.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from swing_trader.autotrade.order_window import (
    KST,
    OrderWindowGuard,
    in_session,
)
from swing_trader.data_sources.errors import DataSourceError


class _FakeTradeClient:
    def __init__(self) -> None:
        self.buys: list[tuple[str, int]] = []
        self.sells: list[tuple[str, int]] = []
        self.balance_calls = 0

    def order_cash_buy(self, ticker, qty):
        self.buys.append((ticker, qty))
        return {"output": {"ODNO": "0001"}}

    def order_cash_sell(self, ticker, qty):
        self.sells.append((ticker, qty))
        return {"output": {"ODNO": "0002"}}

    def inquire_balance(self):
        self.balance_calls += 1
        return []


def _at(h, m):
    return datetime(2026, 5, 20, h, m)


@pytest.mark.parametrize(
    "h,m,expected",
    [
        (8, 59, False),   # 개장 전
        (9, 0, True),     # 개장
        (12, 0, True),
        (15, 29, True),
        (15, 30, False),  # 정규장 마감 = 경계 밖
        (15, 40, False),  # ← 현재 EOD 트리거 시각
        (16, 0, False),
    ],
)
def test_in_session_boundaries(h, m, expected):
    assert in_session(_at(h, m)) is expected


def test_in_session_converts_aware_datetime_to_kst():
    # UTC 06:00 = KST 15:00 → 장중
    utc = datetime(2026, 5, 20, 6, 0, tzinfo=ZoneInfo("UTC"))
    assert in_session(utc) is True
    assert in_session(datetime(2026, 5, 20, 15, 0, tzinfo=KST)) is True


def test_guard_passes_orders_through_during_session():
    inner = _FakeTradeClient()
    g = OrderWindowGuard(inner, now_fn=lambda: _at(10, 0))
    assert g.order_cash_buy("005930", 3)["output"]["ODNO"] == "0001"
    assert g.order_cash_sell("000660", 1)["output"]["ODNO"] == "0002"
    assert inner.buys == [("005930", 3)]
    assert inner.sells == [("000660", 1)]
    assert g.blocked == []


def test_guard_blocks_orders_after_close_without_touching_client():
    # 15:40 = 현재 EOD 시각. 시장가 주문은 KIS에 닿기 전에 로컬에서 막힌다.
    inner = _FakeTradeClient()
    g = OrderWindowGuard(inner, now_fn=lambda: _at(15, 40))
    with pytest.raises(DataSourceError) as e1:
        g.order_cash_buy("005930", 3)
    with pytest.raises(DataSourceError) as e2:
        g.order_cash_sell("000660", 1)
    assert inner.buys == [] and inner.sells == []  # KIS 호출 0
    assert "정규장 밖" in str(e1.value) and "15:40" in str(e1.value)
    assert "정규장 밖" in str(e2.value)
    # 무엇이 막혔는지 호출자가 알림·로그로 쓸 수 있게 남는다.
    assert g.blocked == ["매수 005930 3주", "매도 000660 1주"]


def test_guard_delegates_other_surfaces():
    # 주문 두 표면만 가로채고 잔고·체결 조회 등은 그대로 위임한다.
    inner = _FakeTradeClient()
    g = OrderWindowGuard(inner, now_fn=lambda: _at(15, 40))
    assert g.inquire_balance() == []
    assert inner.balance_calls == 1


def test_guard_requires_an_explicit_clock():
    # 예전 기본값(벽시계)이 곧 어긋남의 발생원이었다 — 호출부가 주입을
    # 빠뜨려도 가드가 조용히 *다른 시각*으로 판정했다. 이제 조립 시점에
    # 즉시 터진다: 시각 주입 경로는 한 줄기여야 한다.
    with pytest.raises(TypeError):
        OrderWindowGuard(_FakeTradeClient())  # type: ignore[call-arg]


def test_guard_does_not_delegate_private_attributes():
    g = OrderWindowGuard(_FakeTradeClient(), now_fn=lambda: _at(10, 0))
    with pytest.raises(AttributeError):
        _ = g._nope
