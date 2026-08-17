"""일별 MTM 종가 프리페치 — 런당 티커 1회 조회 (라운드 4 통합 리뷰 비차단 #1).

배경: 일별 MTM 곡선(``_SlotBook``/``_CapitalBook``)은 **영업일 × 보유종목**마다
``get_ohlcv([t], d, d)`` 단일봉을 요청했고, ``CachedDataSource``에는 메모이제이션이
없어 매 호출이 티커 parquet **파일 전체**를 읽고 단일 IO 뮤텍스를 통과했다.
3년·보유 3종이면 ~2,200회 전체 파일 읽기.

이 스위트의 계약:
- (A) 티커당 bulk 1회로 줄고 그 범위가 **시뮬 캘린더를 넘지 않는다**(look-ahead 0)
- (B) 값은 원 경로(``_day_close`` 단일봉)와 동일 — 범위 밖 요청은 원 경로 폴백
- (C) 거래 레코드 불변 (골든 게이트는 test_backtest_metrics/slippage가 소유)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams
from swing_trader.nodes.sim_adapter import _DayClosePrices

from .test_backtest import _FakeDataSource, _FakeSubRunner, _make_ohlcv
from .test_backtest_metrics import _GOLDEN_TRADES, _golden_run, _records


@dataclass
class _Call:
    tickers: tuple[str, ...]
    start: date
    end: date


class _CountingDataSource(_FakeDataSource):
    """get_ohlcv 호출을 (종목, 구간)으로 전부 기록하는 계측 래퍼."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls: list[_Call] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.calls.append(_Call(tuple(tickers), start, end))
        return super().get_ohlcv(tickers, start, end)

    @property
    def bulk_calls(self) -> list[_Call]:
        return [c for c in self.calls if c.start != c.end]


_BDAYS = [date(2025, 1, d) for d in (2, 3, 6, 7, 8)]


def _ds() -> _CountingDataSource:
    ohlcv = _make_ohlcv(
        "A",
        dates=_BDAYS,
        opens=[100.0, 101.0, 102.0, 103.0, 104.0],
        highs=[101.0, 102.0, 103.0, 104.0, 105.0],
        lows=[99.0, 100.0, 101.0, 102.0, 103.0],
        closes=[100.5, 101.5, 102.5, 103.5, 104.5],
    )
    return _CountingDataSource(ohlcv=ohlcv, business_days=_BDAYS, names={"A": "에이"})


# ─────────────────────────────────────────────────────────────────────
# (A) 프리페치 단위 — 티커당 1회, 시뮬 끝을 넘지 않는 구간
# ─────────────────────────────────────────────────────────────────────


def test_loads_each_ticker_once_and_serves_every_day_from_memory():
    ds = _ds()
    prices = _DayClosePrices(ds, _BDAYS[-1])

    for d in _BDAYS[1:]:
        assert prices.close("A", d) == pytest.approx(
            {d: c for d, c in zip(_BDAYS, [100.5, 101.5, 102.5, 103.5, 104.5])}[d]
        )

    assert len(ds.calls) == 1  # 4일치를 파일 1회 읽기로
    assert ds.calls[0].tickers == ("A",)


def test_prefetch_range_never_passes_the_simulation_calendar_end():
    """look-ahead 방어선 — 프리페치 상한은 시뮬이 실제로 걷는 마지막 영업일."""
    ds = _ds()
    prices = _DayClosePrices(ds, _BDAYS[-1])
    prices.close("A", _BDAYS[1])

    call = ds.calls[0]
    assert call.start == _BDAYS[1]  # 필요해진 날부터 — 과거로 넓히지 않는다
    assert call.end == _BDAYS[-1]  # 시뮬 캘린더 끝을 넘지 않는다


def test_returns_none_for_missing_bar_like_the_single_day_path():
    """거래정지·결손일은 원 경로와 같이 None (호출부는 진입가로 폴백)."""
    ds = _ds()
    prices = _DayClosePrices(ds, date(2025, 1, 20))
    assert prices.close("A", date(2025, 1, 9)) is None  # 데이터에 없는 날
    assert prices.close("ZZZZZ", _BDAYS[1]) is None  # 데이터에 없는 종목


def test_request_before_loaded_range_falls_back_to_single_day_call():
    """적재 구간 밖 요청은 원 경로(단일봉)로 — 캐시가 답을 지어내지 않는다."""
    ds = _ds()
    prices = _DayClosePrices(ds, _BDAYS[-1])
    prices.close("A", _BDAYS[3])  # 1/7부터 적재
    before = len(ds.calls)

    assert prices.close("A", _BDAYS[1]) == pytest.approx(101.5)  # 적재 구간 이전
    assert len(ds.calls) == before + 1
    assert ds.calls[-1].start == ds.calls[-1].end == _BDAYS[1]


def test_no_load_beyond_calendar_end():
    """시뮬 끝을 넘는 날짜는 프리페치를 트리거하지 않는다(원 경로 폴백만)."""
    ds = _ds()
    prices = _DayClosePrices(ds, _BDAYS[-1])
    assert prices.close("A", date(2025, 2, 3)) is None
    assert all(c.start == c.end for c in ds.calls)  # bulk 적재 없음


# ─────────────────────────────────────────────────────────────────────
# (B)(C) 실제 런 배선 — 거래 불변 + 티커당 bulk 1회
# ─────────────────────────────────────────────────────────────────────


def test_backtest_mtm_never_falls_back_to_the_per_day_path(monkeypatch):
    """일별 MTM이 단일봉 경로(``_day_close``)를 한 번도 타지 않는다.

    보유 4일 × 1종 = 옛 코드의 단일봉 4회가 프리페치 1회로 흡수됐다는 뜻.
    (진입봉·청산 판정봉의 단일일 조회는 이 브랜치 이전부터 있던 별개 경로다.)
    """
    from swing_trader.nodes import sim_adapter

    fallbacks: list[tuple[str, date]] = []
    original = sim_adapter._day_close
    monkeypatch.setattr(
        sim_adapter,
        "_day_close",
        lambda ds, t, d: (fallbacks.append((t, d)), original(ds, t, d))[1],
    )

    ds = _ds()
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    TradeNode(
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 2),
            end_date=date(2025, 1, 2),
            max_positions=1,
            hold_days=10,
        )
    ).run_meta(sub_runner, ExecutionContext(data_source=ds, reference_time=_BDAYS[0]))

    assert fallbacks == []
    # 프리페치는 시뮬 캘린더 끝을 넘지 않는다
    assert any(c.end == _BDAYS[-1] for c in ds.bulk_calls)
    assert all(c.end <= _BDAYS[-1] for c in ds.calls)


def test_golden_trade_records_unchanged_under_prefetch():
    """프리페치가 원 경로와 다른 데이터를 주면 여기가 먼저 깨진다."""
    assert _records(_golden_run()) == _GOLDEN_TRADES
    assert _records(_golden_run(initial_capital=10_000_000)) == _GOLDEN_TRADES
