"""필터 노드 look-ahead 부재 회귀 매트릭스.

`.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md`의
검증 모델: 같은 reference_time ``t``에서 (1) 전체 base, (2) ``CutoffDataSource(base, t)``로
두 번 실행 → ticker 집합이 동일하면 그 필터·그 시점에 코드 경로상 look-ahead 누설 없음.

실 KIS DataSource 의존이라 `@pytest.mark.integration` 마커 — 일반 unit run에서는 제외.
실행: `pytest -m integration tests/integration/test_filter_lookahead.py`.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from swing_trader.data_sources.cutoff import CutoffDataSource
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library import filters as F

from .conftest import krx_auth_available, record_finding

pytestmark = pytest.mark.integration


# (NodeClass, params_kwargs, requires_krx_auth) — 13개 시점 의존 필터.
# 디폴트 파라미터 기준 (market_cap_range는 최소 1조 임계 명시).
_FILTER_SPECS: list[tuple[type, dict[str, Any], bool]] = [
    (F.BoxBreakoutFilterNode, {}, False),
    (F.VolumeSurgeFilterNode, {}, False),
    (F.ForeignNetBuyFilterNode, {}, True),
    (F.InstitutionNetBuyFilterNode, {}, True),
    (F.MovingAverageAlignedFilterNode, {}, False),
    (F.NDayHighFilterNode, {}, False),
    (F.MarketCapRangeFilterNode, {"min_marketcap": 1_000_000_000_000}, False),
    (F.MarketCapSizeFilterNode, {}, False),
    (F.TradingValueThresholdFilterNode, {}, False),
    (F.RSIRangeFilterNode, {}, False),
    (F.GoldenCrossFilterNode, {}, False),
    (F.BollingerBreakoutFilterNode, {}, False),
    (F.ListedPeriodFilterNode, {}, False),
]


def _build_input(tickers: list[str]) -> pd.DataFrame:
    """모집단 ticker만 들고 있는 최소 입력 DataFrame.

    필터 노드는 `df["ticker"].tolist()`만 읽고 다른 컬럼은 보존(pass-through)이라
    name 등은 비워둬도 동작 같다.
    """
    return pd.DataFrame({"ticker": tickers})


@pytest.mark.parametrize(
    "node_cls,params_kwargs,requires_krx_auth",
    _FILTER_SPECS,
    ids=[cls.type_name for cls, _, _ in _FILTER_SPECS],
)
def test_filter_lookahead_invariant(
    node_cls,
    params_kwargs,
    requires_krx_auth,
    data_source,
    population_tickers,
    cutoff_dates,
    lookahead_report,
):
    """필터 노드가 reference_time t에서 t 이후 데이터를 보지 않음을 검증."""
    if requires_krx_auth and not krx_auth_available():
        pytest.skip("KRX_ID/KRX_PW not set — investor filters require KRX auth")

    node = node_cls(node_cls.Params(**params_kwargs))
    input_df = _build_input(population_tickers)

    findings_count = 0
    for cutoff in cutoff_dates:
        ctx_full = ExecutionContext(data_source=data_source, reference_time=cutoff)
        ctx_cut = ExecutionContext(
            data_source=CutoffDataSource(data_source, cutoff_date=cutoff),
            reference_time=cutoff,
        )

        out_full = node.run([input_df], ctx_full)
        out_cut = node.run([input_df], ctx_cut)

        full_set = set(out_full["ticker"])
        cut_set = set(out_cut["ticker"])

        if full_set != cut_set:
            record_finding(
                filter_type=node.type_name,
                cutoff_date=cutoff,
                full_only=full_set - cut_set,
                cutoff_only=cut_set - full_set,
            )
            findings_count += 1

    assert findings_count == 0, (
        f"{node.type_name}: {findings_count}/{len(cutoff_dates)} cutoff_dates에서 "
        f"ticker 집합 diff — `.scratch/filter-node-e2e/report.md` 참조"
    )
