"""KisDataSource.get_investor_net_buy / get_market_cap.

investor: inquire-investor (KRX 회원인증 불필요 — KRX_ID/PW 의존 제거).
market_cap: inquire-price hts_avls(억원) → 원 환산.
"""

from __future__ import annotations

import threading
from datetime import date

import pytest

from swing_trader.data_sources.kis.source import KisDataSource
from swing_trader.nodes.errors import PipelineCancelledError
from swing_trader.nodes.progress import restore_sink, set_sink

_INV = ["ticker", "date", "foreign_net_buy", "institution_net_buy"]


class _InvClient:
    def __init__(self, by_ticker: dict[str, list[tuple]]):
        self._b = by_ticker
        self.calls: list[dict] = []

    def get(self, path, tr_id, params):
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        tk = params["FID_INPUT_ISCD"]
        out = [
            {
                "stck_bsop_date": d,
                "frgn_ntby_tr_pbmn": str(f),
                "orgn_ntby_tr_pbmn": str(o),
            }
            for (d, f, o) in self._b.get(tk, [])
        ]
        return {"rt_cd": "0", "output": out}


def _ds(c):
    return KisDataSource(c, cache_dir=None)


def test_investor_maps_amounts_and_filters_range():
    cl = _InvClient(
        {"005930": [
            ("20260110", 100, 200),
            ("20260115", -50, 70),
            ("20260201", 999, 999),  # 범위 밖
        ]}
    )
    out = _ds(cl).get_investor_net_buy(
        ["005930"], date(2026, 1, 10), date(2026, 1, 31)
    )
    assert list(out.columns) == _INV
    assert list(out["foreign_net_buy"]) == [100, -50]
    assert list(out["institution_net_buy"]) == [200, 70]
    assert cl.calls[0]["tr_id"] == "FHKST01010900"
    assert "inquire-investor" in cl.calls[0]["path"]
    # KRX 회원인증 env 불필요 — 호출만으로 동작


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


class _PriceClient:
    def __init__(self, avls_by_ticker: dict[str, str]):
        self._a = avls_by_ticker
        self.calls: list[dict] = []

    def get(self, path, tr_id, params):
        self.calls.append({"path": path, "tr_id": tr_id, "params": dict(params)})
        tk = params["FID_INPUT_ISCD"]
        if tk not in self._a:
            return {"rt_cd": "0", "output": {}}
        return {"rt_cd": "0", "output": {"hts_avls": self._a[tk]}}


def test_market_cap_converts_eokwon_to_won():
    cl = _PriceClient({"005930": "5000000", "000660": "800000"})
    out = _ds(cl).get_market_cap(["005930", "000660"], date(2026, 1, 2))
    assert list(out.columns) == ["ticker", "market_cap"]
    # hts_avls 단위 억원 → 원 (×1e8)
    m = dict(zip(out["ticker"], out["market_cap"]))
    assert m["005930"] == 5000000 * 10**8
    assert m["000660"] == 800000 * 10**8
    assert cl.calls[0]["tr_id"] == "FHKST01010100"
    assert "inquire-price" in cl.calls[0]["path"]


def test_market_cap_missing_ticker_skipped_and_empty_input():
    cl = _PriceClient({"A": "100"})
    out = _ds(cl).get_market_cap(["A", "ZZZ"], date(2026, 1, 2))
    assert set(out["ticker"]) == {"A"}
    empty = _ds(cl).get_market_cap([], None)
    assert len(empty) == 0 and list(empty.columns) == ["ticker", "market_cap"]
