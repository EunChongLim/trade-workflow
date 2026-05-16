"""KisDataSource.get_business_days — 기준종목 OHLCV 거래일 유도 + 영속 캐시.

chk-holiday 미사용(ADR 0004): 영업일 = 광범위 프록시 종목의 거래일 집합.
"""

from __future__ import annotations

from datetime import date

from swing_trader.data_sources.kis.source import KisDataSource


class _RefClient:
    """기준종목 OHLCV만 응답. 호출된 종목/범위 기록."""

    def __init__(self, days_by_ticker: dict[str, list[str]]):
        self._d = days_by_ticker
        self.calls: list[dict] = []

    def get(self, path, tr_id, params):
        self.calls.append(dict(params))
        tk = params["FID_INPUT_ISCD"]
        d1, d2 = params["FID_INPUT_DATE_1"], params["FID_INPUT_DATE_2"]
        out2 = [
            {
                "stck_bsop_date": d,
                "stck_oprc": "1", "stck_hgpr": "1",
                "stck_lwpr": "1", "stck_clpr": "1", "acml_vol": "1",
            }
            for d in self._d.get(tk, []) if d1 <= d <= d2
        ]
        return {"rt_cd": "0", "output2": out2}


def test_derives_sorted_trading_days_in_range():
    cl = _RefClient({"069500": ["20260105", "20260106", "20260109", "20260201"]})
    out = KisDataSource(cl, cache_dir=None).get_business_days(
        date(2026, 1, 5), date(2026, 1, 9)
    )
    assert out == [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 9)]


def test_uses_kodex200_for_modern_range_and_samsung_for_old():
    cl = _RefClient({"069500": ["20200102"], "005930": ["19990104"]})
    ds = KisDataSource(cl, cache_dir=None)
    ds.get_business_days(date(2020, 1, 1), date(2020, 1, 31))
    assert cl.calls[-1]["FID_INPUT_ISCD"] == "069500"
    ds.get_business_days(date(1999, 1, 1), date(1999, 1, 31))  # KODEX200 상장 이전
    assert cl.calls[-1]["FID_INPUT_ISCD"] == "005930"


def test_persistent_cache_avoids_refetch(tmp_path):
    cl = _RefClient({"069500": ["20260105", "20260106"]})
    KisDataSource(cl, cache_dir=tmp_path).get_business_days(
        date(2026, 1, 5), date(2026, 1, 6)
    )
    n = len(cl.calls)
    # 새 인스턴스(=재시작)도 캐시가 범위를 덮으면 client 재호출 0
    out = KisDataSource(cl, cache_dir=tmp_path).get_business_days(
        date(2026, 1, 5), date(2026, 1, 6)
    )
    assert out == [date(2026, 1, 5), date(2026, 1, 6)]
    assert len(cl.calls) == n  # 추가 호출 없음


def test_wider_range_refetches_and_extends(tmp_path):
    cl = _RefClient({"069500": ["20260105", "20260106", "20260205"]})
    ds1 = KisDataSource(cl, cache_dir=tmp_path)
    ds1.get_business_days(date(2026, 1, 5), date(2026, 1, 6))
    n = len(cl.calls)
    out = KisDataSource(cl, cache_dir=tmp_path).get_business_days(
        date(2026, 1, 5), date(2026, 2, 28)
    )  # 더 넓은 범위 → 재fetch
    assert date(2026, 2, 5) in out
    assert len(cl.calls) > n
