"""필터 노드 look-ahead 부재 회귀 매트릭스.

`.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md`의
검증 모델: 같은 reference_time ``t``에서 (1) 전체 base, (2) ``CutoffDataSource(base, t)``로
두 번 실행 → ticker 집합이 동일하면 그 필터·그 시점에 코드 경로상 look-ahead 누설 없음.
지수 기반 *점수* 노드는 행을 안 거르므로 비교 축을 점수 **값**으로 바꿔 같은 모델을 적용한다.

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
from swing_trader.nodes.library import scores as S

from .conftest import krx_auth_available, record_finding

pytestmark = pytest.mark.integration


# (NodeClass, params_kwargs, requires_krx_auth) — 16개 시점 의존 필터.
# 디폴트 파라미터 기준 (market_cap_range는 최소 1조 임계 명시).
#
# 뒤 3개(시황 게이트·섹터 ⑤·섹터 ④)는 `get_index_ohlcv`에 기댄다. 그동안
# `CutoffDataSource`가 그 메서드를 감싸지 않아 `NotImplementedError`로 **잴 수조차
# 없었고**, 하필 이 저장소가 데이터로 "가장 강력한 안전장치"라 입증한 계열이
# 통째로 사각지대였다 (감사 F-2). cutoff가 지수도 clip하면서 매트릭스에 합류.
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
    (F.MarketTrendFilterNode, {}, False),
    (F.SectorTrendFilterNode, {}, False),
    (F.SectorMomentumFilterNode, {}, False),
]

# 지수 기반 *점수* 노드 — 필터와 달리 행을 걸러내지 않아 ticker 집합 비교로는
# 아무것도 못 잡는다(항상 동일). 비교 축을 **점수 컬럼 값**으로 바꿔야 잰다.
# (NodeClass, params_kwargs, 점수 컬럼)
_SCORE_SPECS: list[tuple[type, dict[str, Any], str]] = [
    (S.RelativeStrengthScoreNode, {}, "score_rel_strength"),
    (S.RegimeWeightScoreNode, {}, "weight_regime"),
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


@pytest.mark.parametrize(
    "node_cls,params_kwargs,score_column",
    _SCORE_SPECS,
    ids=[cls.type_name for cls, _, _ in _SCORE_SPECS],
)
def test_index_score_lookahead_invariant(
    node_cls,
    params_kwargs,
    score_column,
    data_source,
    population_tickers,
    cutoff_dates,
    lookahead_report,
):
    """지수 기반 *점수* 노드의 look-ahead 부재 — 비교 축은 점수 **값**.

    Score 노드는 행을 걸러내지 않으므로 ticker 집합은 언제나 같다. 그래서
    필터 매트릭스의 잣대를 그대로 쓰면 항상 PASS가 나오는 가짜 통과가 된다 —
    cutoff 유무로 `score_column` 값이 달라지는지를 본다.
    """
    node = node_cls(node_cls.Params(**params_kwargs))
    input_df = _build_input(population_tickers)

    findings_count = 0
    for cutoff in cutoff_dates:
        ctx_full = ExecutionContext(data_source=data_source, reference_time=cutoff)
        ctx_cut = ExecutionContext(
            data_source=CutoffDataSource(data_source, cutoff_date=cutoff),
            reference_time=cutoff,
        )

        full = node.run([input_df], ctx_full).set_index("ticker")[score_column]
        cut = node.run([input_df], ctx_cut).set_index("ticker")[score_column]

        # NaN == NaN으로 취급 — 데이터 부족은 양쪽 모두 NaN이면 일치.
        diff = full.compare(cut)
        if len(diff) > 0:
            record_finding(
                filter_type=node.type_name,
                cutoff_date=cutoff,
                full_only=set(diff.index),
                cutoff_only=set(),
            )
            findings_count += 1

    assert findings_count == 0, (
        f"{node.type_name}: {findings_count}/{len(cutoff_dates)} cutoff_dates에서 "
        f"`{score_column}` 값 diff — `.scratch/filter-node-e2e/report.md` 참조"
    )
