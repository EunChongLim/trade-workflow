"""S4 게이트 — 봉-generic 노드의 intraday look-ahead 부재 회귀.

기존 일봉 하네스(test_filter_lookahead.py)와 같은 방법론: 같은 기준 시점에서
(1) 전체 데이터 base, (2) ``CutoffDataSource(base, cutoff_ts=t)`` 두 번 실행해
결과가 같으면 그 노드는 t 이후 봉을 본 흔적이 없다. cutoff가 실제로 미래
봉을 가린다는 사실(하네스의 유효성)은 test_cutoff.py가 증명한다.

혼합 시간축의 핵심 단면도 함께 고정한다: intraday 컨텍스트에서 generic 노드는
ts ≤ t의 분봉만, D-native 노드는 **직전 세션까지의 일봉**만 본다.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from swing_trader.data_sources.cutoff import CutoffDataSource
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.filters import PriceVsMovingAverageFilterNode
from swing_trader.nodes.library.intraday import VWAPPullbackFilterNode

REF_DAY = date(2026, 8, 21)
REF_TS = datetime(2026, 8, 21, 10, 30)


class _MixedDS:
    """일봉 + 15m 분봉을 함께 주는 fake — 미래 봉(오늘 오후·오늘 일봉) 포함.

    미래 데이터가 '있는데도' cutoff 실행과 결과가 같아야 look-ahead 0 증명이
    된다. 오후 봉은 가격을 크게 흔들어(1000) 미래를 보면 반드시 결과가 바뀐다.
    """

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        rows = []
        for t in tickers:
            for d_off in (2, 1, 0):
                day = REF_DAY - timedelta(days=d_off)
                ts = datetime.combine(day, time(9, 15))
                while ts.time() <= time(15, 30):
                    # 오후(미래) 봉은 가격 폭등 — 보면 티가 난다
                    px = 1000.0 if (day == REF_DAY and ts > REF_TS) else 100.0
                    if start <= ts <= end:
                        rows.append(
                            {"ticker": t, "ts": ts, "open": px, "high": px,
                             "low": px, "close": px, "volume": 10}
                        )
                    ts += timedelta(minutes=15)
        return pd.DataFrame(
            rows, columns=["ticker", "ts", "open", "high", "low", "close", "volume"]
        )

    def get_ohlcv(self, tickers, start, end):
        rows = []
        for t in tickers:
            for d_off in (2, 1, 0):
                day = REF_DAY - timedelta(days=d_off)
                px = 1000.0 if day == REF_DAY else 100.0  # 오늘 일봉 = 미래
                if start <= day <= end:
                    rows.append(
                        {"ticker": t, "date": pd.Timestamp(day), "open": px,
                         "high": px, "low": px, "close": px, "volume": 10}
                    )
        return pd.DataFrame(
            rows, columns=["ticker", "date", "open", "high", "low", "close", "volume"]
        )


def _ctx(ds) -> ExecutionContext:
    return ExecutionContext(
        data_source=ds,
        reference_time=REF_DAY,
        timeframe="15m",
        reference_ts=REF_TS,
    )


def _df():
    return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])


def _cut(base) -> CutoffDataSource:
    return CutoffDataSource(base, cutoff_date=REF_DAY, cutoff_ts=REF_TS)


def test_generic_node_sees_no_future_bars_in_intraday():
    # 봉-generic 전환 노드(눌림 price_vs_ma)가 15m 컨텍스트에서 미래 봉 무관.
    node = PriceVsMovingAverageFilterNode(
        PriceVsMovingAverageFilterNode.Params(ma_period=5, direction="above")
    )
    base = _MixedDS()
    full = node.run([_df()], _ctx(base))
    cut = node.run([_df()], _ctx(_cut(base)))
    assert set(full["ticker"]) == set(cut["ticker"])


def test_intraday_node_sees_no_future_bars():
    node = VWAPPullbackFilterNode(VWAPPullbackFilterNode.Params(band_pct=1.0))
    base = _MixedDS()
    full = node.run([_df()], _ctx(base))
    cut = node.run([_df()], _ctx(_cut(base)))
    assert set(full["ticker"]) == set(cut["ticker"])
    # 유효성: VWAP이 오전 봉(100)만으로 계산됐다면 통과해야 정상 —
    # 미래 오후 봉(1000)이 섞였다면 현재가 100은 밴드 밖이라 탈락했을 것.
    assert list(cut["ticker"]) == ["005930"]


def test_daily_native_data_is_previous_session_at_intraday_cutoff():
    # D-native 노드가 보는 일봉 시야: cutoff_ts(장중)에서 오늘 일봉 비가시.
    cut = _cut(_MixedDS())
    daily = cut.get_ohlcv(["005930"], REF_DAY - timedelta(days=5), REF_DAY)
    assert daily["date"].max() == pd.Timestamp(REF_DAY - timedelta(days=1))
    assert float(daily.iloc[-1]["close"]) == 100.0  # 미래(오늘=1000) 미포함