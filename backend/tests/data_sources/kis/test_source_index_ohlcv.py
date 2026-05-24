"""KisDataSource.get_index_ohlcv — inquire-daily-indexchartprice (Sheet 71).

지수(KOSPI=0001, KOSDAQ=1001) 일별 OHLCV. 종목 단위가 아니므로 ticker 컬럼은
응답에 포함되지 않는다.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis.source import KisDataSource

_INDEX_COLS = ["date", "open", "high", "low", "close", "volume"]


class _FakeClient:
    """Sheet 71 body 흉내. 응답에 50건/콜 캡 모사 (FHKUP03500100 명세)."""

    def __init__(self, rows_by_index: dict[str, list[tuple]], page_max: int = 50):
        self._rows = rows_by_index
        self._page_max = page_max
        self.calls: list[dict] = []

    def get(self, path: str, tr_id: str, params: dict) -> dict:
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        code = params["FID_INPUT_ISCD"]
        d1 = params["FID_INPUT_DATE_1"]
        d2 = params["FID_INPUT_DATE_2"]
        rows = [r for r in self._rows.get(code, []) if d1 <= r[0] <= d2]
        rows.sort(key=lambda r: r[0], reverse=True)  # 최신순
        page = rows[: self._page_max]
        out2 = [
            {
                "stck_bsop_date": r[0],
                "bstp_nmix_oprc": str(r[1]),
                "bstp_nmix_hgpr": str(r[2]),
                "bstp_nmix_lwpr": str(r[3]),
                "bstp_nmix_prpr": str(r[4]),
                "acml_vol": str(r[5]),
            }
            for r in page
        ]
        return {"rt_cd": "0", "output1": {}, "output2": out2}


def _ds(client) -> KisDataSource:
    return KisDataSource(client, cache_dir=None)


def test_kospi_normalized_long_form_with_correct_tr_id_and_market_code():
    cl = _FakeClient(
        {
            "0001": [
                ("20260105", 2500.0, 2520.0, 2480.0, 2510.0, 100000),
                ("20260106", 2510.0, 2540.0, 2495.0, 2530.0, 120000),
            ]
        }
    )
    out = _ds(cl).get_index_ohlcv("0001", date(2026, 1, 5), date(2026, 1, 6))

    assert list(out.columns) == _INDEX_COLS
    assert "ticker" not in out.columns  # 지수는 단일 — ticker 컬럼 없음
    assert list(out["close"]) == [2510.0, 2530.0]
    assert list(out["high"]) == [2520.0, 2540.0]
    assert list(out["low"]) == [2480.0, 2495.0]
    assert list(out["open"]) == [2500.0, 2510.0]
    assert list(out["volume"]) == [100000, 120000]
    assert list(pd.to_datetime(out["date"]).dt.strftime("%Y%m%d")) == [
        "20260105", "20260106"
    ]

    # KIS Sheet 71 명세 검증
    call = cl.calls[0]
    assert call["tr_id"] == "FHKUP03500100"
    assert call["path"] == "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice"
    assert call["params"]["FID_COND_MRKT_DIV_CODE"] == "U"  # 업종
    assert call["params"]["FID_INPUT_ISCD"] == "0001"
    assert call["params"]["FID_PERIOD_DIV_CODE"] == "D"
    assert call["params"]["FID_INPUT_DATE_1"] == "20260105"
    assert call["params"]["FID_INPUT_DATE_2"] == "20260106"


def test_kosdaq_index_code_passed_through():
    cl = _FakeClient(
        {"1001": [("20260105", 800.0, 810.0, 795.0, 805.0, 50000)]}
    )
    out = _ds(cl).get_index_ohlcv("1001", date(2026, 1, 5), date(2026, 1, 5))
    assert list(out["close"]) == [805.0]
    assert cl.calls[0]["params"]["FID_INPUT_ISCD"] == "1001"


def test_pagination_over_50_rows_backward():
    # Sheet 71은 50건/콜 캡 → 2025-01 ~ 2025-06 평일 ~120행 → 페이지 3+ 필요
    rows = [
        (f"2025{m:02d}{d:02d}", 2500 + d, 2510 + d, 2490 + d, 2505 + d, 1000)
        for m in (1, 2, 3, 4, 5, 6) for d in range(1, 29)
    ]  # 168행
    cl = _FakeClient({"0001": rows}, page_max=50)
    out = _ds(cl).get_index_ohlcv("0001", date(2025, 1, 1), date(2025, 6, 28))

    got_dates = sorted(pd.to_datetime(out["date"]).dt.strftime("%Y%m%d"))
    assert got_dates == sorted(r[0] for r in rows)
    assert len(cl.calls) >= 3  # 168 / 50 = 3.36 → 최소 4페이지


def test_empty_response_returns_empty_frame():
    cl = _FakeClient({"0001": []})
    out = _ds(cl).get_index_ohlcv("0001", date(2026, 1, 1), date(2026, 1, 5))
    assert list(out.columns) == _INDEX_COLS
    assert len(out) == 0


def test_client_error_wrapped():
    class _Boom:
        def get(self, *a, **k):
            raise RuntimeError("kis is down")

    with pytest.raises(DataSourceError):
        _ds(_Boom()).get_index_ohlcv("0001", date(2026, 1, 1), date(2026, 1, 2))
