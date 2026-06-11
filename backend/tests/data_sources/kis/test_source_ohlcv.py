"""KisDataSource.get_ohlcv — inquire-daily-itemchartprice 정규화/페이지네이션/취소."""

from __future__ import annotations

import threading
from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis.source import KisDataSource
from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.nodes.progress import restore_sink, set_sink

_COLS = ["ticker", "date", "open", "high", "low", "close", "volume"]


class _FakeClient:
    """KIS body를 흉내내는 fake. ticker별 (date,o,h,l,c,v) 행 공급, 100건/콜 모사."""

    def __init__(self, rows_by_ticker: dict[str, list[tuple]]):
        self._rows = rows_by_ticker
        self.calls: list[dict] = []

    def get(self, path: str, tr_id: str, params: dict) -> dict:
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        tk = params["FID_INPUT_ISCD"]
        d1 = params["FID_INPUT_DATE_1"]
        d2 = params["FID_INPUT_DATE_2"]
        rows = [r for r in self._rows.get(tk, []) if d1 <= r[0] <= d2]
        rows.sort(key=lambda r: r[0], reverse=True)  # KIS는 최신순
        page = rows[:100]  # 100건/콜 제한 모사
        out2 = [
            {
                "stck_bsop_date": r[0],
                "stck_oprc": str(r[1]),
                "stck_hgpr": str(r[2]),
                "stck_lwpr": str(r[3]),
                "stck_clpr": str(r[4]),
                "acml_vol": str(r[5]),
            }
            for r in page
        ]
        return {"rt_cd": "0", "output1": {}, "output2": out2}


def _ds(client) -> KisDataSource:
    return KisDataSource(client, cache_dir=None)


def test_empty_tickers_returns_empty_frame():
    out = _ds(_FakeClient({})).get_ohlcv([], date(2026, 1, 1), date(2026, 1, 2))
    assert list(out.columns) == _COLS and len(out) == 0


def test_single_ticker_normalized_long_form():
    cl = _FakeClient(
        {"005930": [
            ("20260105", 100, 110, 95, 105, 1000),
            ("20260106", 105, 115, 100, 112, 2000),
        ]}
    )
    out = _ds(cl).get_ohlcv(["005930"], date(2026, 1, 5), date(2026, 1, 6))
    assert list(out.columns) == _COLS
    assert list(out["ticker"]) == ["005930", "005930"]
    assert list(out["close"]) == [105.0, 112.0]
    assert list(out["volume"]) == [1000, 2000]
    assert list(pd.to_datetime(out["date"]).dt.strftime("%Y%m%d")) == [
        "20260105", "20260106"
    ]
    # 수정주가 파라미터
    assert cl.calls[0]["params"]["FID_ORG_ADJ_PRC"] == "0"
    assert cl.calls[0]["params"]["FID_PERIOD_DIV_CODE"] == "D"
    assert cl.calls[0]["tr_id"] == "FHKST03010100"


def test_multi_ticker_concat_and_progress():
    cl = _FakeClient(
        {
            "A": [("20260105", 1, 1, 1, 1, 10)],
            "B": [("20260105", 2, 2, 2, 2, 20)],
        }
    )
    events: list[dict] = []
    prev = set_sink("n", events.append, min_interval=0.0)
    try:
        out = _ds(cl).get_ohlcv(["A", "B"], date(2026, 1, 5), date(2026, 1, 5))
    finally:
        restore_sink(prev)
    assert set(out["ticker"]) == {"A", "B"}
    progress = [e for e in events if e["type"] == "node_progress"]
    assert [e["done"] for e in progress] == [1, 2]
    # 이슈 02 사용자 가시 신호 핀 — 미캐시 구간이 KIS 실호출임을 label로 명시
    assert all(e["label"] == "KIS 실호출(OHLCV)" for e in progress)


def test_pagination_over_100_rows():
    rows = [
        (f"2025{m:02d}{d:02d}", 1, 1, 1, 1, 1)
        for m in (1, 2, 3, 4, 5, 6) for d in range(1, 29)
    ]  # 168행 > 100 → 2페이지 이상
    cl = _FakeClient({"X": rows})
    out = _ds(cl).get_ohlcv(["X"], date(2025, 1, 1), date(2025, 6, 28))
    got = sorted(pd.to_datetime(out["date"]).dt.strftime("%Y%m%d"))
    assert got == sorted(r[0] for r in rows)  # 전부 수집(중복 없이)
    assert len(cl.calls) >= 2  # 페이지네이션 발생


def test_cancel_mid_loop_not_wrapped():
    cl = _FakeClient({t: [("20260105", 1, 1, 1, 1, 1)] for t in "ABCDE"})
    cancel = threading.Event()
    base_get = cl.get

    def get_then_cancel(path, tr_id, params):
        r = base_get(path, tr_id, params)
        cancel.set()
        return r

    cl.get = get_then_cancel
    prev = set_sink("n", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError):
            _ds(cl).get_ohlcv(list("ABCDE"), date(2026, 1, 5), date(2026, 1, 5))
    finally:
        restore_sink(prev)


def test_client_error_wrapped():
    class _Boom:
        def get(self, *a, **k):
            raise DataSourceError(source="kis", query="x", cause=RuntimeError("e"))

    with pytest.raises(DataSourceError):
        _ds(_Boom()).get_ohlcv(["A"], date(2026, 1, 1), date(2026, 1, 2))
