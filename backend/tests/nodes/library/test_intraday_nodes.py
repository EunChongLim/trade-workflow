"""intraday 전용 노드 3종 (ADR 0014 S4) — 분봉 데이터로만 성립하는 어휘.

파라미터 명명 규율: 봉 수는 ``*_bars`` (일봉 노드의 period=영업일과 구분 —
"20봉선 오해" 차단의 이름 층위). 셋 다 data_timeframe="execution",
supported_timeframes는 intraday 전용(D 제외 — 일봉 스펙에 못 들어간다).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.intraday import (
    IntradayVolumeSurgeFilterNode,
    OpeningRangeBreakoutFilterNode,
    VWAPPullbackFilterNode,
)

REF = datetime(2026, 8, 21, 10, 30)


class _DS:
    """15m 봉 공급 fake — (ticker, ts) → (o,h,l,c,v) dict 주입."""

    def __init__(self, bars: dict[str, list[tuple[datetime, float, float, float, float, int]]]):
        self._bars = bars

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        rows = []
        for t in tickers:
            for ts, o, h, lo, c, v in self._bars.get(t, []):
                if start <= ts <= end:
                    rows.append(
                        {"ticker": t, "ts": ts, "open": o, "high": h,
                         "low": lo, "close": c, "volume": v}
                    )
        return pd.DataFrame(
            rows, columns=["ticker", "ts", "open", "high", "low", "close", "volume"]
        )


def _ctx(ds) -> ExecutionContext:
    return ExecutionContext(
        data_source=ds,
        reference_time=REF.date(),
        timeframe="15m",
        reference_ts=REF,
    )


def _session_bars(day: date, closes_and_vols: list[tuple[float, int]]):
    """09:15부터 15m 간격 봉 — (close, volume) 리스트로 간단 생성 (o=h=l=c)."""
    out = []
    ts = datetime.combine(day, time(9, 15))
    for c, v in closes_and_vols:
        out.append((ts, c, c, c, c, v))
        ts += timedelta(minutes=15)
    return out


def _df(tickers):
    return pd.DataFrame([{"ticker": t, "name": t} for t in tickers])


# ── 분봉 거래량 급증 ────────────────────────────────────────────────────────


def test_intraday_volume_surge_passes_only_surge():
    day = REF.date()
    ds = _DS(
        {
            # 직전 5봉 평균 100 → 현재 봉(10:30) 350 = 3.5배 ≥ 3.0 통과
            "A": _session_bars(day, [(10, 100)] * 5 + [(10, 350)]),
            # 현재 봉 200 = 2.0배 < 3.0 탈락
            "B": _session_bars(day, [(10, 100)] * 5 + [(10, 200)]),
        }
    )
    node = IntradayVolumeSurgeFilterNode(
        IntradayVolumeSurgeFilterNode.Params(lookback_bars=5, multiplier=3.0)
    )
    out = node.run([_df(["A", "B"])], _ctx(ds))
    assert list(out["ticker"]) == ["A"]


def test_intraday_volume_surge_insufficient_bars_drops():
    ds = _DS({"A": _session_bars(REF.date(), [(10, 100)] * 3)})
    node = IntradayVolumeSurgeFilterNode(
        IntradayVolumeSurgeFilterNode.Params(lookback_bars=5, multiplier=3.0)
    )
    out = node.run([_df(["A"])], _ctx(ds))
    assert len(out) == 0


def test_intraday_nodes_are_intraday_only_vocabulary():
    assert "D" not in IntradayVolumeSurgeFilterNode.supported_timeframes
    assert "15m" in IntradayVolumeSurgeFilterNode.supported_timeframes
    assert IntradayVolumeSurgeFilterNode.data_timeframe == "execution"
    assert VWAPPullbackFilterNode.data_timeframe == "execution"
    assert OpeningRangeBreakoutFilterNode.data_timeframe == "execution"


# ── VWAP 눌림 ───────────────────────────────────────────────────────────────


def test_vwap_pullback_passes_near_vwap():
    day = REF.date()
    # A: 봉들 100,102,104 → 뒤로 갈수록 위 → 현재 봉 101.5 = VWAP(102) 근처 통과
    ds = _DS(
        {
            "A": _session_bars(day, [(100, 10), (102, 10), (104, 10), (101.5, 10)]),
            # B: 현재 봉 120 — VWAP에서 멀다 (통과 불가)
            "B": _session_bars(day, [(100, 10), (102, 10), (104, 10), (120, 10)]),
        }
    )
    node = VWAPPullbackFilterNode(VWAPPullbackFilterNode.Params(band_pct=1.0))
    out = node.run([_df(["A", "B"])], _ctx(ds))
    assert list(out["ticker"]) == ["A"]


def test_vwap_pullback_needs_min_bars():
    ds = _DS({"A": _session_bars(REF.date(), [(100, 10), (100, 10)])})
    node = VWAPPullbackFilterNode(
        VWAPPullbackFilterNode.Params(band_pct=5.0, min_bars=3)
    )
    out = node.run([_df(["A"])], _ctx(ds))
    assert len(out) == 0


def test_vwap_uses_only_todays_session():
    # 전일 봉이 섞여 있어도 VWAP은 당일 누적만으로 계산 (당일 세션 격리).
    day = REF.date()
    prev = _session_bars(day - timedelta(days=1), [(1000, 999)] * 26)
    today = _session_bars(day, [(100, 10), (102, 10), (104, 10), (101.5, 10)])
    ds = _DS({"A": prev + today})
    node = VWAPPullbackFilterNode(VWAPPullbackFilterNode.Params(band_pct=1.0))
    out = node.run([_df(["A"])], _ctx(ds))
    assert list(out["ticker"]) == ["A"]  # 전일 1000이 끼면 VWAP이 튀어 탈락했을 것


# ── 시가 레인지 돌파 ────────────────────────────────────────────────────────


def test_opening_range_breakout():
    day = REF.date()
    ds = _DS(
        {
            # OR(첫 2봉 고가) = 105. 현재 봉 종가 107 > 105 → 통과
            "A": _session_bars(day, [(105, 10), (104, 10), (103, 10), (107, 10)]),
            # 현재 봉 104 < 105 → 탈락
            "B": _session_bars(day, [(105, 10), (104, 10), (103, 10), (104, 10)]),
        }
    )
    node = OpeningRangeBreakoutFilterNode(
        OpeningRangeBreakoutFilterNode.Params(opening_bars=2)
    )
    out = node.run([_df(["A", "B"])], _ctx(ds))
    assert list(out["ticker"]) == ["A"]


def test_opening_range_not_formed_yet_drops():
    # 당일 봉이 opening_bars 이하라 레인지 형성 전 — 판정 불가 = 탈락.
    ds = _DS({"A": _session_bars(REF.date(), [(105, 10), (106, 10)])})
    node = OpeningRangeBreakoutFilterNode(
        OpeningRangeBreakoutFilterNode.Params(opening_bars=2)
    )
    out = node.run([_df(["A"])], _ctx(ds))
    assert len(out) == 0


def test_intraday_node_refuses_daily_context():
    node = IntradayVolumeSurgeFilterNode(IntradayVolumeSurgeFilterNode.Params())
    with pytest.raises(Exception):
        node.run(
            [_df(["A"])],
            ExecutionContext(data_source=_DS({}), reference_time=REF.date()),
        )
