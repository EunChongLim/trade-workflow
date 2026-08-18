"""KisDataSource.get_business_days — 기준종목 OHLCV 거래일 유도 + 영속 캐시.

chk-holiday 미사용(ADR 0004): 영업일 = 광범위 프록시 종목의 거래일 집합.
"""

from __future__ import annotations

import json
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


# ─────────────────────────────────────────────────────────────────────
# 캐시 범위 = *실제 확보한* 마지막 영업일 (감사 §3-3 / P0 #5)
# 요청 범위를 적으면 확보하지 못한 구간이 영원히 "영업일 아님"으로 굳는다.
# ─────────────────────────────────────────────────────────────────────


def test_cache_end_is_last_obtained_day_not_requested_end(tmp_path):
    """요청보다 짧게 받아도 그 뒤 구간을 커버로 주장하지 않는다."""
    cl = _RefClient({"069500": ["20260105", "20260106"]})
    ds = KisDataSource(cl, cache_dir=tmp_path)
    ds.get_business_days(date(2026, 1, 5), date(2026, 3, 31))  # 확보는 1/6까지

    raw = json.loads((tmp_path / "kis_business_days_v2.json").read_text())
    assert raw["end"] == "2026-01-06"


def test_unobtained_range_is_refetched_not_served_as_empty(tmp_path):
    """확보 못 한 구간은 다음 호출에서 다시 묻는다 — 조용한 전일 스킵 차단.

    자동매매 시나리오: 오늘 봉이 아직 없는 시각에 ``(오늘, 오늘)``을 한 번
    물으면 옛 코드는 ``end=오늘``을 굳혀 그날 내내 cache hit 빈 목록을 돌려주고
    (= "오늘은 영업일 아님") 15:40 EOD가 통째로 사라졌다.
    """
    cl = _RefClient({"069500": ["20260105", "20260106"]})
    ds = KisDataSource(cl, cache_dir=tmp_path)
    assert ds.get_business_days(date(2026, 1, 7), date(2026, 1, 7)) == []
    n = len(cl.calls)

    cl._d["069500"].append("20260107")  # 장중 → 오늘 봉이 뒤늦게 나왔다
    out = KisDataSource(cl, cache_dir=tmp_path).get_business_days(
        date(2026, 1, 7), date(2026, 1, 7)
    )

    assert len(cl.calls) > n, "빈 구간을 cache hit으로 돌려주면 안 됨"
    assert out == [date(2026, 1, 7)]


def test_nothing_obtained_writes_no_cache(tmp_path):
    cl = _RefClient({"069500": []})
    ds = KisDataSource(cl, cache_dir=tmp_path)
    assert ds.get_business_days(date(2026, 1, 5), date(2026, 1, 6)) == []
    assert not (tmp_path / "kis_business_days_v2.json").exists()


def test_legacy_v1_cache_file_is_ignored(tmp_path):
    """v1은 ``end``에 요청 범위를 적어 미확보 구간까지 커버로 주장 — 무시한다."""
    (tmp_path / "kis_business_days.json").write_text(
        json.dumps(
            {"start": "2018-01-01", "end": "2026-10-04", "days": ["2026-01-05"]}
        )
    )
    cl = _RefClient({"069500": ["20260105", "20260106"]})

    out = KisDataSource(cl, cache_dir=tmp_path).get_business_days(
        date(2026, 1, 6), date(2026, 1, 6)
    )

    assert out == [date(2026, 1, 6)], "v1 캐시를 믿으면 빈 목록이 나온다"


def test_extending_range_fetches_only_the_tail(tmp_path):
    """앞쪽이 캐시로 커버되면 모자란 꼬리만 증분 fetch."""
    cl = _RefClient({"069500": ["20260105", "20260106", "20260205"]})
    ds = KisDataSource(cl, cache_dir=tmp_path)
    ds.get_business_days(date(2026, 1, 5), date(2026, 1, 6))
    cl.calls.clear()

    out = ds.get_business_days(date(2026, 1, 5), date(2026, 2, 28))

    assert out == [date(2026, 1, 5), date(2026, 1, 6), date(2026, 2, 5)]
    assert cl.calls[0]["FID_INPUT_DATE_1"] == "20260107", "확보한 다음 날부터만 재fetch"
