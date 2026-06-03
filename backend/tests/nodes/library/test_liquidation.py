"""청산 신호 노드 — positions 주입 + 당일 OHLCV로 decide_exit 래핑 (ADR 0008 슬라이스 3).

노드가 청산 대상 + exit_reason + price_policy를 결정하고, 엔진이 price_policy를
체결가로 해석한다 (갭-체결 ADR 0001 보존). 행위는 노드 public run으로 검증.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.liquidation import LiquidationSignalNode


class _FakeDS:
    """ticker별 당일 1봉만 응답하는 fake."""

    def __init__(self, bars: dict[str, tuple[float, float, float, float]]):
        self._bars = bars  # ticker -> (open, high, low, close)

    def get_ohlcv(self, tickers, start, end) -> pd.DataFrame:
        rows = [
            {
                "ticker": t,
                "date": pd.Timestamp(start),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
            }
            for t in tickers
            if t in self._bars
            for (o, h, lo, c) in [self._bars[t]]
        ]
        return pd.DataFrame(rows)


def test_liquidation_node_metadata():
    assert LiquidationSignalNode.category == NodeCategory.LIQUIDATION
    assert LiquidationSignalNode.type_name == "liquidation_signal"


def test_liquidation_triggers_stop_loss_intraday():
    # 평균단가 100, 손절 5% → stop 95. 당일 저가 93이 95를 장중 터치 → stop 정책.
    df = pd.DataFrame([{"ticker": "A", "avg_price": 100.0, "days_held": 3}])
    ds = _FakeDS({"A": (98.0, 99.0, 93.0, 95.0)})
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 10))

    node = LiquidationSignalNode(LiquidationSignalNode.Params(stop_loss_pct=0.05))
    out = node.run([df], ctx)

    assert list(out["ticker"]) == ["A"]
    assert out.iloc[0]["exit_reason"] == "stop_loss"
    assert out.iloc[0]["price_policy"] == "stop"
    assert out.iloc[0]["exit_price"] == 95.0  # 평균단가 100 × (1 − 0.05)


def test_liquidation_drops_untriggered():
    # 손절/익절 미터치 → 청산 대상 아님(행 제거).
    df = pd.DataFrame([{"ticker": "A", "avg_price": 100.0, "days_held": 1}])
    ds = _FakeDS({"A": (100.0, 103.0, 98.0, 101.0)})  # 95~110 미터치
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 10))

    node = LiquidationSignalNode(
        LiquidationSignalNode.Params(stop_loss_pct=0.05, take_profit_pct=0.10)
    )
    out = node.run([df], ctx)

    assert len(out) == 0
    assert "ticker" in out.columns  # 빈 결과도 스키마 유지
