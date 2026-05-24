"""KisDataSource.get_investor_net_buy — investor-trade-by-stock-daily 기반.

ADR 0004 "추가 — 2026-05-25" 절: FHKST01010900 inquire-investor(과거 조회 불가,
단위 백만원 미통일)에서 FHPTJ04160001 investor-trade-by-stock-daily로 교체.
FID_INPUT_DATE_1 페이지네이션 + 백만원→원 단위 변환.
"""

from __future__ import annotations

import threading
from datetime import date

import pytest

from swing_trader.data_sources.kis.source import KisDataSource
from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.nodes.progress import restore_sink, set_sink

_INV = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]

_NEW_PATH = "/uapi/domestic-stock/v1/quotations/investor-trade-by-stock-daily"
_NEW_TR = "FHPTJ04160001"


class _InvClient:
    """FHPTJ04160001 fake — FID_INPUT_DATE_1 이하 ≤30영업일치 output2 반환.

    by_ticker: {ticker: [(date_str, frgn_million, orgn_million), ...]} — 단위는 백만원.
    호출자가 페이지네이션하면 date1을 줄여가며 다시 호출, fake는 date1 이하 30개를 줌.
    """

    def __init__(self, by_ticker: dict[str, list[tuple]]):
        self._b = by_ticker
        self.calls: list[dict] = []

    def get(self, path, tr_id, params):
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        tk = params["FID_INPUT_ISCD"]
        date1 = params.get("FID_INPUT_DATE_1", "")
        all_rows = sorted(self._b.get(tk, []), key=lambda r: r[0], reverse=True)
        eligible = [r for r in all_rows if not date1 or r[0] <= date1]
        page = eligible[:30]
        out2 = [
            {
                "stck_bsop_date": d,
                "frgn_ntby_tr_pbmn": str(f),
                "orgn_ntby_tr_pbmn": str(o),
            }
            for (d, f, o) in page
        ]
        return {"rt_cd": "0", "output1": {}, "output2": out2}


def _ds(c):
    return KisDataSource(c, cache_dir=None)


def test_investor_uses_new_endpoint_with_date_param():
    """ADR 0004: FHPTJ04160001 / investor-trade-by-stock-daily + FID_INPUT_DATE_1."""
    cl = _InvClient({"005930": [("20260110", 100, 200)]})
    _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 1), date(2026, 1, 31)
    )
    assert cl.calls[0]["tr_id"] == _NEW_TR
    assert cl.calls[0]["path"] == _NEW_PATH
    # end 일자가 FID_INPUT_DATE_1 (YYYYMMDD)로 전달돼야 함
    assert cl.calls[0]["params"]["FID_INPUT_DATE_1"] == "20260131"
    assert cl.calls[0]["params"]["FID_COND_MRKT_DIV_CODE"] == "J"
    assert cl.calls[0]["params"]["FID_INPUT_ISCD"] == "005930"


def test_investor_converts_million_won_to_won():
    """ADR 0004 결정 3: 응답값(백만원) × 1,000,000 = 원."""
    cl = _InvClient({"005930": [
        ("20260115", 100, -50),    # 100백만원 → 100_000_000원
        ("20260120", -1007516, 7), # -1조 75억 매도 (라이브 005930 20260522 실측)
    ]})
    out = _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 1), date(2026, 1, 31)
    )
    assert list(out.columns) == _INV
    # date 오름차순 정렬 가정 — fake가 reverse, source는 reorder 안 함이라 응답 순서 그대로
    rows = out.set_index(out["date"].astype(str))
    assert int(rows.loc["2026-01-15", "foreign_net_buy"]) == 100 * 1_000_000
    assert int(rows.loc["2026-01-15", "institution_net_buy"]) == -50 * 1_000_000
    assert int(rows.loc["2026-01-20", "foreign_net_buy"]) == -1_007_516 * 1_000_000
    assert int(rows.loc["2026-01-20", "institution_net_buy"]) == 7 * 1_000_000


def test_investor_maps_amounts_and_filters_range():
    cl = _InvClient(
        {"005930": [
            ("20260110", 100, 200),
            ("20260115", -50, 70),
            ("20260201", 999, 999),  # 범위 밖 (end=20260131 초과)
        ]}
    )
    out = _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 10), date(2026, 1, 31)
    )
    assert list(out.columns) == _INV
    # 범위 안 2개만, 단위 원 변환 적용
    vals = set(out["foreign_net_buy"].tolist())
    assert vals == {100 * 1_000_000, -50 * 1_000_000}


def test_investor_paginates_when_range_exceeds_30_days():
    """60영업일치 데이터 → 2회 호출. 두 번째 호출 FID_INPUT_DATE_1 < 첫 번째."""
    # 1월·3월 각 30일 = 60일 (둘 다 31일 있어 페이지 경계 깔끔)
    rows = [(f"202601{d:02d}", d, d * 2) for d in range(1, 31)] + \
           [(f"202603{d:02d}", d, d * 2) for d in range(1, 31)]
    cl = _InvClient({"005930": rows})
    out = _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 1), date(2026, 3, 31)
    )
    assert len(cl.calls) >= 2, f"expected ≥2 paginated calls, got {len(cl.calls)}"
    first_date1 = cl.calls[0]["params"]["FID_INPUT_DATE_1"]
    second_date1 = cl.calls[1]["params"]["FID_INPUT_DATE_1"]
    assert first_date1 == "20260331"
    assert second_date1 < first_date1, "page 2 date1 must move earlier"
    # 전 60일치 모두 반환됨
    assert len(out) == 60


def test_investor_pagination_stops_when_earliest_reaches_start():
    """응답 가장 오래된 일자가 start_s 이하면 더 호출 안 함."""
    rows = [(f"202601{d:02d}", d, d) for d in range(1, 31)]  # 30일치, 단일 페이지
    cl = _InvClient({"005930": rows})
    _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 1), date(2026, 1, 31)
    )
    # 한 페이지로 start까지 도달했으므로 추가 호출 없어야 함
    assert len(cl.calls) == 1


def test_investor_empty_ticker_skipped_others_returned():
    cl = _InvClient({"A": [], "B": [("20260110", 5, 6)]})
    out = _ds(cl).get_investor_net_buy(
        ["A", "B"], date(2026, 1, 1), date(2026, 1, 31)
    )
    assert set(out["ticker"]) == {"B"}


def test_investor_all_empty_returns_empty_with_columns():
    out = _ds(_InvClient({"A": []})).get_investor_net_buy(
        ["A"], date(2026, 1, 1), date(2026, 1, 2)
    )
    assert len(out) == 0 and list(out.columns) == _INV


def test_investor_cancel_mid_loop():
    cl = _InvClient({t: [("20260110", 1, 1)] for t in "ABC"})
    cancel = threading.Event()
    base = cl.get

    def g(p, t, pr):
        cancel.set()
        return base(p, t, pr)

    cl.get = g
    prev = set_sink("n", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError):
            _ds(cl).get_investor_net_buy(
                list("ABC"), date(2026, 1, 1), date(2026, 1, 31)
            )
    finally:
        restore_sink(prev)
