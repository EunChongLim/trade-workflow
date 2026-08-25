"""S4 — 노드 시간축 계약(data_timeframe)과 load_bars 헬퍼.

핵심 제약: **일봉 경로는 기존 호출과 바이트 동일** — load_bars의 D 분기는
노드가 스스로 계산하던 (daily_start, today) 창을 그대로 쓴다(골든 비트 동일).
intraday 분기만 새 능력: reference_ts까지의 완결 봉 bars개를 세션 환산 패딩
으로 가져와 ts→date 개명한 같은 모양의 프레임을 준다 — 노드의 iloc(봉 수)
계산이 두 경로에서 동일하게 성립한다.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from swing_trader.nodes.base import ALL_TIMEFRAMES, ExecutionContext, Node
from swing_trader.nodes.lookback import load_bars


class _RecordingDS:
    def __init__(self):
        self.daily_calls: list[tuple] = []
        self.intraday_calls: list[tuple] = []

    def get_ohlcv(self, tickers, start, end):
        self.daily_calls.append((tuple(tickers), start, end))
        return pd.DataFrame(
            [
                {"ticker": t, "date": pd.Timestamp(end), "open": 1.0,
                 "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1}
                for t in tickers
            ]
        )

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        self.intraday_calls.append((tuple(tickers), start, end, timeframe))
        return pd.DataFrame(
            [
                {"ticker": t, "ts": end, "open": 2.0, "high": 2.0,
                 "low": 2.0, "close": 2.0, "volume": 2}
                for t in tickers
            ]
        )


def test_context_defaults_are_daily_and_additive():
    ctx = ExecutionContext()
    assert ctx.timeframe == "D"
    assert ctx.reference_ts is None


def test_node_data_timeframe_default_is_daily():
    assert Node.data_timeframe == "D"
    assert "15m" in ALL_TIMEFRAMES and "D" in ALL_TIMEFRAMES


def test_load_bars_daily_uses_exact_window():
    # D 경로 = 노드가 주는 (daily_start, now()) 그대로 — 골든 비트 동일의 근거.
    ds = _RecordingDS()
    ctx = ExecutionContext(data_source=ds, reference_time=date(2024, 3, 29))
    out = load_bars(ctx, ["005930"], bars=21, daily_start=date(2024, 2, 1))
    assert ds.daily_calls == [(("005930",), date(2024, 2, 1), date(2024, 3, 29))]
    assert ds.intraday_calls == []
    assert list(out.columns)[:2] == ["ticker", "date"]


def test_load_bars_intraday_fetches_bars_window_and_renames_ts():
    ds = _RecordingDS()
    ref = datetime(2026, 8, 21, 10, 30)
    ctx = ExecutionContext(
        data_source=ds,
        reference_time=date(2026, 8, 21),
        timeframe="15m",
        reference_ts=ref,
    )
    out = load_bars(ctx, ["005930"], bars=21, daily_start=date(2026, 7, 1))
    assert ds.daily_calls == []
    (tickers, start, end, tf) = ds.intraday_calls[0]
    assert tf == "15m" and end == ref
    # 21봉 ÷ 26봉/일 = 1세션 → 달력일 패딩(×2+14) 이상 과거에서 시작
    assert start < datetime(2026, 8, 21, 9, 0)
    # ts → date 개명 — 노드의 sort_values("date")·iloc 계산이 그대로 성립
    assert "date" in out.columns and "ts" not in out.columns
    assert out.iloc[0]["close"] == 2.0


def test_load_bars_intraday_requires_reference_ts():
    ctx = ExecutionContext(
        data_source=_RecordingDS(), timeframe="15m", reference_ts=None
    )
    with pytest.raises(ValueError):
        load_bars(ctx, ["005930"], bars=5, daily_start=date(2026, 8, 1))
