"""CandleChartOutputNode 단위 테스트.

작업 단위 4: 입력 DataFrame의 각 ticker에 대해 OHLCV + 이평선을 fetch하여
``ohlcv`` nested 컬럼으로 추가. 거래 마커(entry_date/exit_date 등)는 입력 컬럼을
그대로 보존하여 프론트가 자동 감지.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.candle_chart import (
    CandleChartOutputNode,
    CandleChartParams,
)


class _FakeDataSource(DataSource):
    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
    ):
        self._ohlcv = ohlcv if ohlcv is not None else pd.DataFrame()
        self._business_days = business_days or []
        self.ohlcv_calls: list[tuple[list[str], date, date]] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        self.ohlcv_calls.append((list(tickers), start, end))
        if len(self._ohlcv) == 0:
            return self._ohlcv
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        return [d for d in self._business_days if start <= d <= end]


def _ohlcv_rows(ticker: str, dates: list[str], closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": c,
                "high": c + 1,
                "low": c - 1,
                "close": c,
                "volume": 1000 + i,
            }
            for i, (d, c) in enumerate(zip(dates, closes))
        ]
    )


# ─────────────────────────────────────────────────────────────────────
# 메타데이터 / 파라미터
# ─────────────────────────────────────────────────────────────────────


def test_metadata():
    assert CandleChartOutputNode.type_name == "candle_chart"
    assert CandleChartOutputNode.category == NodeCategory.OUTPUT
    assert CandleChartOutputNode.display_name


def test_params_defaults():
    p = CandleChartParams()
    assert p.period_days == 120
    assert p.ma_periods == [5, 20, 60]


def test_params_rejects_empty_ma_periods_and_negative():
    with pytest.raises(Exception):
        CandleChartParams(ma_periods=[0, 5])
    # 빈 리스트는 허용 (이평선 없이 캔들 + 거래량만)
    p = CandleChartParams(ma_periods=[])
    assert p.ma_periods == []


# ─────────────────────────────────────────────────────────────────────
# 핵심 동작
# ─────────────────────────────────────────────────────────────────────


def test_passes_through_input_columns_and_adds_ohlcv_nested_column():
    dates = [f"2025-01-{d:02d}" for d in [2, 3, 6, 7, 8, 9, 10, 13, 14, 15]]
    bdays = [pd.Timestamp(d).date() for d in dates]
    ohlcv = _ohlcv_rows("005930", dates, [100 + i for i in range(len(dates))])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame(
        [{"ticker": "005930", "name": "삼성전자", "entry_date": date(2025, 1, 7)}]
    )
    node = CandleChartOutputNode(CandleChartParams(period_days=10, ma_periods=[3]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 15))

    out = node.run([df_in], ctx)

    # 입력 컬럼 모두 보존 + ohlcv 컬럼 추가
    assert {"ticker", "name", "entry_date", "ohlcv"}.issubset(out.columns)
    row = out.iloc[0]
    assert row["ticker"] == "005930"
    assert row["name"] == "삼성전자"
    assert row["entry_date"] == date(2025, 1, 7)

    series = row["ohlcv"]
    assert isinstance(series, list)
    assert len(series) == 10
    first = series[0]
    assert set(first.keys()) >= {"date", "open", "high", "low", "close", "volume", "ma_3"}
    # ma_3: 처음 2개는 NaN, 3번째부터 평균
    assert first["ma_3"] is None or (isinstance(first["ma_3"], float) and first["ma_3"] != first["ma_3"])  # NaN check
    third = series[2]
    assert isinstance(third["ma_3"], float)
    assert third["ma_3"] == pytest.approx((100 + 101 + 102) / 3)


def test_multiple_tickers_each_get_own_ohlcv():
    dates = ["2025-01-02", "2025-01-03", "2025-01-06"]
    bdays = [pd.Timestamp(d).date() for d in dates]
    ohlcv = pd.concat(
        [
            _ohlcv_rows("005930", dates, [100, 101, 102]),
            _ohlcv_rows("000660", dates, [200, 201, 202]),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성"},
            {"ticker": "000660", "name": "하이닉스"},
        ]
    )
    node = CandleChartOutputNode(CandleChartParams(period_days=3, ma_periods=[]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 6))
    out = node.run([df_in], ctx)

    assert len(out) == 2
    samsung = out[out["ticker"] == "005930"].iloc[0]
    hynix = out[out["ticker"] == "000660"].iloc[0]
    assert samsung["ohlcv"][0]["close"] == 100
    assert hynix["ohlcv"][0]["close"] == 200


def test_fetch_range_is_period_days_before_reference_time():
    dates = ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08"]
    bdays = [pd.Timestamp(d).date() for d in dates]
    ohlcv = _ohlcv_rows("005930", dates, [100, 101, 102, 103, 104])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    # reference_time=2025-01-08, period_days=3 → 직전 3영업일 = 1/6, 1/7, 1/8
    node = CandleChartOutputNode(CandleChartParams(period_days=3, ma_periods=[]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 8))
    out = node.run([df_in], ctx)

    series = out.iloc[0]["ohlcv"]
    assert len(series) == 3
    closes = [s["close"] for s in series]
    assert closes == [102, 103, 104]


def test_empty_input_returns_empty_with_columns():
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=[])
    df_in = pd.DataFrame(columns=["ticker", "name"])
    node = CandleChartOutputNode(CandleChartParams())
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 15))
    out = node.run([df_in], ctx)

    assert len(out) == 0
    assert "ticker" in out.columns


def test_ticker_with_no_ohlcv_yields_empty_series():
    # 영업일 없음 → OHLCV 빈 결과
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=[])
    df_in = pd.DataFrame([{"ticker": "UNKNOWN"}])
    node = CandleChartOutputNode(CandleChartParams())
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 15))
    out = node.run([df_in], ctx)

    assert len(out) == 1
    assert out.iloc[0]["ohlcv"] == []


def test_multiple_ma_periods_all_added():
    dates = [f"2025-01-{d:02d}" for d in [2, 3, 6, 7, 8]]
    bdays = [pd.Timestamp(d).date() for d in dates]
    ohlcv = _ohlcv_rows("005930", dates, [100, 110, 120, 130, 140])
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays)

    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = CandleChartOutputNode(CandleChartParams(period_days=5, ma_periods=[2, 3]))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 8))
    out = node.run([df_in], ctx)

    series = out.iloc[0]["ohlcv"]
    last = series[-1]
    assert "ma_2" in last
    assert "ma_3" in last
    # ma_2 of last 2: avg(130, 140) = 135
    assert last["ma_2"] == pytest.approx(135.0)
    # ma_3 of last 3: avg(120, 130, 140) = 130
    assert last["ma_3"] == pytest.approx(130.0)


def test_node_is_registered_in_library():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    assert CandleChartOutputNode in ALL_LIBRARY_NODES


def test_cancels_mid_ticker_loop_via_unified_sink_channel():
    """ticker 루프가 sink의 cancel_event로 중단된다 (context.cancel_event
    미설정 — 단일 채널 통일 검증). 부분 fetch 후 즉시 중단."""
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cancel = threading.Event()
    dates = ["2025-01-02", "2025-01-03", "2025-01-06"]
    bdays = [pd.Timestamp(d).date() for d in dates]
    ohlcv = pd.concat(
        [
            _ohlcv_rows("005930", dates, [100, 101, 102]),
            _ohlcv_rows("000660", dates, [200, 201, 202]),
        ],
        ignore_index=True,
    )

    class _CancellingDS(_FakeDataSource):
        def get_ohlcv(self, tickers, start, end):
            cancel.set()  # 첫 ticker fetch 후 중단 신호
            return super().get_ohlcv(tickers, start, end)

    ds = _CancellingDS(ohlcv=ohlcv, business_days=bdays)
    df_in = pd.DataFrame(
        [{"ticker": "005930", "name": "삼성"}, {"ticker": "000660", "name": "하이닉스"}]
    )
    node = CandleChartOutputNode(CandleChartParams(period_days=3, ma_periods=[]))
    # context.cancel_event는 None — 통일된 sink 채널만으로 중단돼야 함
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 6))

    prev = set_sink("cc", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError, match="candle_chart ticker="):
            node.run([df_in], ctx)
    finally:
        restore_sink(prev)

    # 첫 ticker만 fetch (두 번째 루프 상단에서 중단)
    assert len(ds.ohlcv_calls) == 1


# ── 기본값이 화면에 보여야 한다 (감사 F-8) ─────────────────────────────────
#
# 프론트 파라미터 패널은 ``params_schema``의 ``default``를 읽어 새 노드를 시드한다
# (frontend `schema-utils.defaultParamsFromSchema`). pydantic v2는
# ``default_factory``의 결과를 JSON Schema에 싣지 않으므로, factory로 두면 화면은
# **빈 칸**인데 실행하면 MA_5/20/60이 그려진다 — 설명("빈 리스트면 이평선 없음")과
# 실제가 갈린다. 리터럴 default로 그 간극을 닫았고, 이 테스트가 되돌아가는 것을 막는다.


def test_ma_periods_default_is_visible_in_json_schema():
    schema = CandleChartParams.model_json_schema()
    assert schema["properties"]["ma_periods"]["default"] == [5, 20, 60]


def test_ma_periods_default_is_not_shared_between_instances():
    a = CandleChartParams()
    b = CandleChartParams()
    a.ma_periods.append(999)
    assert b.ma_periods == [5, 20, 60]


def test_explicit_empty_ma_periods_means_no_moving_average():
    # 화면에서 칸을 비운 것 = 진짜 빈 리스트. 기본값과 구분된다.
    assert CandleChartParams(ma_periods=[]).ma_periods == []
