"""청산 신호 노드 — positions 주입 + 당일 OHLCV로 decide_exit 래핑 (ADR 0008 슬라이스 3).

노드가 청산 대상 + exit_reason + price_policy를 결정하고, 엔진이 price_policy를
체결가로 해석한다 (갭-체결 ADR 0001 보존). 행위는 노드 public run으로 검증.
"""

from __future__ import annotations

from datetime import date, timedelta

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


class _FakeMultiDayDS:
    """ticker별 여러 날 OHLCV — 20MA·변동성 계산용 (ADR 0008 슬라이스 5)."""

    def __init__(self, by_ticker):
        self._by = by_ticker  # ticker -> list[(date, o, h, lo, c)]

    def get_ohlcv(self, tickers, start, end) -> pd.DataFrame:
        rows = [
            {
                "ticker": t,
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
            }
            for t in tickers
            for (d, o, h, lo, c) in self._by.get(t, [])
            if start <= d <= end
        ]
        return pd.DataFrame(rows)


def _flat_then_today(close_today, last_low=None):
    """과거 20일 종가 100 평탄 + 당일 1봉. (date, o,h,lo,c) 리스트와 today 반환."""
    base = date(2025, 1, 1)
    bars = [(base + timedelta(days=i), 100.0, 101.0, 99.0, 100.0) for i in range(20)]
    today = base + timedelta(days=20)
    lo = last_low if last_low is not None else close_today - 1.0
    bars.append((today, 100.0, max(100.0, close_today), lo, close_today))
    return bars, today


def test_liquidation_ma_break_on_close_below_ma():
    # 과거 20일 종가 100 평탄, 당일 종가 95 → 20MA≈99.75, close 95 < MA → ma_break(종가)
    bars, today = _flat_then_today(close_today=95.0)
    ds = _FakeMultiDayDS({"A": bars})
    df = pd.DataFrame([{"ticker": "A", "avg_price": 90.0, "days_held": 30}])
    ctx = ExecutionContext(data_source=ds, reference_time=today)

    node = LiquidationSignalNode(LiquidationSignalNode.Params(ma_break_period=20))
    out = node.run([df], ctx)

    assert out.iloc[0]["exit_reason"] == "ma_break"
    assert out.iloc[0]["price_policy"] == "close"
    assert out.iloc[0]["exit_price"] == 95.0  # 당일 종가


def test_liquidation_disaster_stop_gap_down_at_open():
    # 진입가 100, 재앙 10% → 재앙선 90. 당일 시가 88이 갭 관통 → disaster_stop(시가)
    df = pd.DataFrame([{"ticker": "A", "avg_price": 100.0, "days_held": 1}])
    ds = _FakeDS({"A": (88.0, 92.0, 85.0, 90.0)})
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 10))

    node = LiquidationSignalNode(LiquidationSignalNode.Params(disaster_stop_pct=0.10))
    out = node.run([df], ctx)

    assert out.iloc[0]["exit_reason"] == "disaster_stop"
    assert out.iloc[0]["price_policy"] == "open"
    assert out.iloc[0]["exit_price"] == 88.0  # 갭 시가


def test_liquidation_disaster_stop_intraday():
    # 갭 없음(시가 95), 장중 저가 89가 재앙선 90 터치 → disaster_stop(임계가 90)
    df = pd.DataFrame([{"ticker": "A", "avg_price": 100.0, "days_held": 1}])
    ds = _FakeDS({"A": (95.0, 96.0, 89.0, 92.0)})
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 10))

    node = LiquidationSignalNode(LiquidationSignalNode.Params(disaster_stop_pct=0.10))
    out = node.run([df], ctx)

    assert out.iloc[0]["exit_reason"] == "disaster_stop"
    assert out.iloc[0]["price_policy"] == "disaster_stop"
    assert out.iloc[0]["exit_price"] == 90.0  # 진입가 100 × (1 − 0.10)


def test_liquidation_volatility_exit_when_recent_vol_spikes():
    # 과거 평탄(100) + 최근 급변(90→110) → 단기/장기 변동성 비율 ↑ → volatility_exit(종가)
    base = date(2025, 1, 1)
    closes = [100.0, 100.0, 100.0, 100.0, 90.0, 110.0]  # 마지막 = 당일
    bars = [
        (base + timedelta(days=i), c, c + 1.0, c - 1.0, c)
        for i, c in enumerate(closes)
    ]
    today = bars[-1][0]
    ds = _FakeMultiDayDS({"A": bars})
    df = pd.DataFrame([{"ticker": "A", "avg_price": 95.0, "days_held": 5}])
    ctx = ExecutionContext(data_source=ds, reference_time=today)

    node = LiquidationSignalNode(
        LiquidationSignalNode.Params(
            vol_short_period=2, vol_long_period=4, vol_exit_ratio=1.3
        )
    )
    out = node.run([df], ctx)

    assert out.iloc[0]["exit_reason"] == "volatility_exit"
    assert out.iloc[0]["price_policy"] == "close"
    assert out.iloc[0]["exit_price"] == 110.0  # 당일 종가
