"""ListedPeriodFilterNode 테스트.

상장 후 경과일수가 ``min_days_since_ipo`` 이상인 종목만 통과. 상장일은
``DataSource.get_listing_dates``(KIS .mst 마스터 내장 필드)에서 조회 — KIS
HTTP 호출 0회. 상장일을 알 수 없는 ticker(마스터에 없거나 파싱 불가)는
보수적으로 탈락.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import (
    ListedPeriodFilterNode,
    ListedPeriodFilterParams,
)


class _ListingDateDataSource(DataSource):
    """get_listing_dates만 명시적으로 제어 — 필터 로직을 격리 검증."""

    def __init__(self, listing: dict[str, date]):
        self._listing = listing
        self.listing_calls: list[list[str]] = []

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        self.listing_calls.append(list(tickers))
        rows = [
            {"ticker": t, "listing_date": self._listing[t]}
            for t in tickers
            if t in self._listing
        ]
        return pd.DataFrame(rows, columns=["ticker", "listing_date"])

    def get_ohlcv(self, tickers, start, end):
        raise NotImplementedError

    def get_investor_net_buy(self, tickers, start, end):
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):
        raise NotImplementedError

    def get_ticker_names(self, tickers):
        raise NotImplementedError

    def get_market_cap_size(self, tickers):
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):
        raise NotImplementedError

    def get_business_days(self, start, end):
        raise NotImplementedError


def test_keeps_seasoned_drops_new_and_unknown():
    ds = _ListingDateDataSource(
        {
            "OLD": date(2010, 1, 4),  # 충분히 오래됨
            "NEW": date(2026, 3, 1),  # ref 기준 76일 — 신규
            # "UNKNOWN"은 상장일 미상 (결과에 없음)
        }
    )
    df_in = pd.DataFrame(
        [
            {"ticker": "OLD", "name": "올드"},
            {"ticker": "NEW", "name": "뉴"},
            {"ticker": "UNKNOWN", "name": "미상"},
        ]
    )
    node = ListedPeriodFilterNode(ListedPeriodFilterParams(min_days_since_ipo=365))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)

    assert list(out["ticker"]) == ["OLD"]
    # 컬럼 보존 (Filter 계약)
    assert set(out.columns) == {"ticker", "name"}


def test_boundary_exactly_min_days_passes():
    ds = _ListingDateDataSource({"EDGE": date(2025, 5, 16)})  # ref와 정확히 365일 차
    df_in = pd.DataFrame([{"ticker": "EDGE"}])
    node = ListedPeriodFilterNode(ListedPeriodFilterParams(min_days_since_ipo=365))
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)

    assert list(out["ticker"]) == ["EDGE"]


def test_empty_input_preserves_columns():
    ds = _ListingDateDataSource({})
    df_in = pd.DataFrame(columns=["ticker", "name", "score_x"])
    node = ListedPeriodFilterNode(ListedPeriodFilterParams())
    ctx = ExecutionContext(data_source=ds, reference_time=date(2026, 5, 16))

    out = node.run([df_in], ctx)

    assert len(out) == 0
    assert set(out.columns) == {"ticker", "name", "score_x"}
    # 빈 입력이면 외부 호출 자체가 없어야 (낭비 방지)
    assert ds.listing_calls == []


def test_metadata_and_category():
    assert ListedPeriodFilterNode.type_name == "listed_period_filter"
    assert ListedPeriodFilterNode.category == NodeCategory.FILTER
    assert ListedPeriodFilterNode.display_name


def test_registered_in_library():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    assert ListedPeriodFilterNode in ALL_LIBRARY_NODES
