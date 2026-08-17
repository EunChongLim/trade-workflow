"""백테스트 지표 정직성 + 코스피 벤치마크 (.scratch/product-benchmark/issues/01).

이 스위트의 1번 계약은 **거래 시뮬레이션 불변**이다. 계측(곡선·지표)을 고치는
작업이 진입/청산 결정을 건드리면 골든 회귀(``test_trade_records_are_unchanged``)가
가장 먼저 깨진다 — 지표 테스트보다 위에 둔 이유.

나머지는 (A) 일별 MTM 곡선, (B) 재정의 지표, (C) 옛 값 개명 보존,
(D) 벤치마크 병기 순.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams

from .test_backtest import _FakeDataSource, _FakeSubRunner, _make_ohlcv

# ─────────────────────────────────────────────────────────────────────
# 골든 시나리오 — 거래 레코드 회귀 게이트
# ─────────────────────────────────────────────────────────────────────

_BDAYS = [
    date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20, 21, 22)
]

_CLOSES = {
    "A": [100, 102, 105, 104, 107, 110, 112, 111, 113, 118, 120, 119, 121, 125, 124],
    "B": [50, 49, 48, 46, 44, 43, 42, 41, 40, 39, 38, 37, 36, 35, 34],
    "C": [200, 201, 199, 202, 203, 201, 200, 204, 205, 203, 206, 207, 205, 208, 209],
}


def _bars(ticker: str) -> pd.DataFrame:
    """종가 리스트에서 결정적 OHLC 생성 — open=전일 종가, high/low=±1% 여유."""
    closes = [float(c) for c in _CLOSES[ticker]]
    opens = [closes[0]] + closes[:-1]
    highs = [max(o, c) * 1.01 for o, c in zip(opens, closes)]
    lows = [min(o, c) * 0.99 for o, c in zip(opens, closes)]
    return _make_ohlcv(ticker, _BDAYS, opens, highs, lows, closes)


def _golden_run(**overrides):
    """골든 시나리오 실행 — 3종목·15영업일·손절/익절/시간청산 혼합."""
    ohlcv = pd.concat([_bars(t) for t in ("A", "B", "C")], ignore_index=True)
    ds = overrides.pop("ds", None) or _FakeDataSource(
        ohlcv=ohlcv, business_days=_BDAYS, names={"A": "에이", "B": "비", "C": "씨"}
    )
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 2): [
                {"ticker": "A", "score_x": 90.0},
                {"ticker": "B", "score_x": 80.0},
                {"ticker": "C", "score_x": 70.0},
            ],
            date(2025, 1, 8): [{"ticker": "C", "score_x": 85.0}],
            date(2025, 1, 14): [
                {"ticker": "B", "score_x": 60.0},
                {"ticker": "A", "score_x": 95.0},
            ],
        }
    )
    kwargs = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": date(2025, 1, 16),
        "max_positions": 2,
        "interval": 2,
        "hold_days": 6,
        "stop_loss_pct": 0.05,
        "take_profit_pct": 0.10,
        "sort_by_column": "score_x",
    }
    kwargs.update(overrides)
    params = TradeParams(**kwargs)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(params).run_meta(sub_runner, ctx)


def _records(df: pd.DataFrame) -> list[tuple]:
    return [
        (
            r["ticker"],
            r["entry_date"].isoformat(),
            round(float(r["entry_price"]), 6),
            r["exit_date"].isoformat(),
            round(float(r["exit_price"]), 6),
            r["exit_reason"],
            round(float(r["return_pct"]), 9),
        )
        for _, r in df.iterrows()
    ]


# 지표 수술 *이전* 코드에서 뜬 거래 레코드. 이 값이 바뀌면 계측이 아니라
# 시뮬레이션을 건드린 것이다 (절대 제약 위반).
_GOLDEN_TRADES: list[tuple] = [
    ("B", "2025-01-03", 50.0, "2025-01-07", 47.5, "stop_loss", -0.052184672),
    ("A", "2025-01-03", 100.0, "2025-01-09", 110.0, "take_profit", 0.097470379),
    ("C", "2025-01-08", 202.0, "2025-01-16", 206.0, "time", 0.017456787),
    ("A", "2025-01-15", 113.0, "2025-01-21", 124.3, "take_profit", 0.097470379),
    ("C", "2025-01-17", 206.0, "2025-01-22", 209.0, "end_of_data", 0.012229962),
    ("B", "2025-01-22", 35.0, "2025-01-22", 34.0, "end_of_data", -0.030805379),
]


# 같은 시나리오 + 자본 레이어(initial_capital) 활성. 사이징·현금제약·주수가
# 얽힌 경로도 계측 수술에 무관함을 못 박는다.
_GOLDEN_TRADES_CAPITAL: list[tuple] = list(_GOLDEN_TRADES)
_GOLDEN_SHARES = [99986, 49992, 23457, 45343, 25164, 155453]


def test_trade_records_are_unchanged():
    """거래 레코드(종목·날짜·가격·사유·수익률)는 지표 수술 전후 동일."""
    assert _records(_golden_run()) == _GOLDEN_TRADES


def test_trade_records_are_unchanged_with_capital_layer():
    """자본 레이어를 켠 같은 시나리오도 거래 레코드 동일 (사이징 불변)."""
    out = _golden_run(initial_capital=10_000_000)
    assert _records(out) == _GOLDEN_TRADES_CAPITAL
    assert list(out["shares"]) == _GOLDEN_SHARES
