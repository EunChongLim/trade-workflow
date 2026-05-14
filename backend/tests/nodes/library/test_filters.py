"""BoxBreakoutFilterNode 테스트.

날짜 처리는 테스트 결정성을 위해 ``_today`` helper를 monkeypatch한다.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory, ParamsBase
from swing_trader.nodes.library import filters as filters_module
from swing_trader.nodes.library.filters import BoxBreakoutFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, ohlcv: pd.DataFrame):
        self._ohlcv = ohlcv
        self.calls: list[tuple[list[str], date, date]] = []

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        self.calls.append((list(tickers), start, end))
        return self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()


def _ohlcv_rows(ticker: str, dates: list[str], closes: list[float], highs: list[float], lows: list[float]) -> list[dict]:
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "open": c,
            "high": h,
            "low": l,
            "close": c,
            "volume": 0,
        }
        for d, c, h, l in zip(dates, closes, highs, lows)
    ]


@pytest.fixture
def fixed_today(monkeypatch):
    """today를 2026-05-14로 고정."""
    monkeypatch.setattr(filters_module, "_today", lambda: date(2026, 5, 14))


def test_box_breakout_metadata():
    assert BoxBreakoutFilterNode.category == NodeCategory.FILTER
    assert BoxBreakoutFilterNode.type_name == "box_breakout_filter"


def test_box_breakout_passes_ticker_that_broke_out(fixed_today):
    # box_period=3, breakout_pct=5
    # 직전 3일 high.max() = 100, 기준일 close = 110 → 110 > 100*1.05=105 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 110],
            highs=[92, 97, 100, 99, 112],
            lows=[88, 93, 95, 96, 105],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = BoxBreakoutFilterNode(
        BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_box_breakout_filters_out_non_breakout(fixed_today):
    # 기준일 close=104 → 100*1.05=105 미만 → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 104],
            highs=[92, 97, 100, 99, 105],
            lows=[88, 93, 95, 96, 102],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = BoxBreakoutFilterNode(
        BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]  # 컬럼 보존


def test_box_breakout_mixed_tickers(fixed_today):
    # 두 종목: 005930은 돌파, 000660은 미돌파
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 110],
            highs=[92, 97, 100, 99, 112],
            lows=[88, 93, 95, 96, 105],
        )
        + _ohlcv_rows(
            "000660",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[200, 210, 215, 208, 220],
            highs=[205, 212, 220, 210, 222],  # 직전 박스 high.max=220
            lows=[195, 205, 210, 205, 215],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )

    node = BoxBreakoutFilterNode(
        BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_box_breakout_skips_tickers_with_insufficient_data(fixed_today):
    # box_period=3 필요 + 기준일 1일 = 4일 데이터 필요. 3일만 줌 → 자동 skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 100, 200],
            highs=[100, 100, 200],
            lows=[100, 100, 100],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = BoxBreakoutFilterNode(
        BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_box_breakout_raises_when_no_data_source(fixed_today):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_box_breakout_params_validation():
    # box_period >= 2
    with pytest.raises(Exception):
        BoxBreakoutFilterNode.Params(box_period=1)
    # breakout_pct >= 0
    with pytest.raises(Exception):
        BoxBreakoutFilterNode.Params(breakout_pct=-1)
