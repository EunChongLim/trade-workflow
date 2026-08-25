"""S5 — spec.timeframe의 실행 배선: 컨텍스트 전파·sub-spec 상속·reference_ts 주입.

가드(ADR 0013)가 열리는 슬라이스의 배선 계약:
  1. Pipeline.run은 spec.timeframe을 ExecutionContext.timeframe으로 전파한다.
  2. 메타노드의 역할 sub-spec은 부모 spec의 timeframe을 상속한다 — 안 하면
     intraday 전용 노드가 서브 검증(규칙 2)에서 "D 스펙" 취급으로 깨진다.
  3. run_role_at(reference_ts=...)가 sub-pipeline 컨텍스트에 봉 종료 시각을
     주입한다 (엔진 → 타점/청산 노드의 기준 봉).
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from swing_trader.nodes import pipeline as pipeline_mod
from swing_trader.nodes.base import (
    ExecutionContext,
    FilterNode,
    ParamsBase,
    SourceNode,
)
from swing_trader.nodes.pipeline import Pipeline, PipelineSpec
from swing_trader.nodes.registry import register_node

from ._dummies import ALL_DUMMIES


class CtxProbeSource(SourceNode):
    """실행 컨텍스트를 기록하는 소스 — 배선 관측면."""

    type_name = "ctx_probe_source"
    display_name = "Ctx Probe"
    Params = ParamsBase
    supported_timeframes = frozenset({"D", "15m"})
    data_timeframe = "none"
    seen: list[ExecutionContext] = []

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        CtxProbeSource.seen.append(context)
        return pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])


class IntradayOnlyTiming(FilterNode):
    type_name = "intraday_only_timing"
    display_name = "Intraday Only Timing"
    Params = ParamsBase
    supported_timeframes = frozenset({"15m"})
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        return df


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(
        pipeline_mod, "SUPPORTED_TIMEFRAMES", frozenset({"D", "15m"})
    )
    for cls in ALL_DUMMIES:
        register_node(cls)
    register_node(CtxProbeSource)
    register_node(IntradayOnlyTiming)
    CtxProbeSource.seen = []


def _spec_15m() -> PipelineSpec:
    return PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "src", "type": "ctx_probe_source", "params": {}},
                {"id": "src2", "type": "ctx_probe_source", "params": {}},
                {"id": "t", "type": "intraday_only_timing", "params": {}},
                {"id": "m", "type": "dummy_meta", "params": {}},
            ],
            "edges": [
                {"source": "src", "target": "m"},
                {"source": "src2", "target": "t"},
                {"source": "t", "target": "m", "target_port": "타점"},
            ],
            "timeframe": "15m",
        }
    )


def test_run_propagates_timeframe_into_context(registered):
    spec = PipelineSpec.model_validate(
        {
            "nodes": [{"id": "src", "type": "ctx_probe_source", "params": {}}],
            "edges": [],
            "timeframe": "15m",
        }
    )
    Pipeline(spec).run(ExecutionContext(reference_time=date(2026, 8, 21)))
    assert CtxProbeSource.seen[-1].timeframe == "15m"


def test_role_sub_specs_inherit_parent_timeframe(registered):
    p = Pipeline(_spec_15m())
    subs = p._extract_role_sub_specs("m")
    assert subs["타점"].timeframe == "15m"
    assert subs["발굴"].timeframe == "15m"
    # intraday 전용 노드가 담긴 타점 sub-spec이 서브 검증을 통과해야 한다 —
    # timeframe 미상속이면 규칙 2("D 스펙에 15m 전용 노드")로 즉시 깨진다.
    Pipeline(subs["타점"])


def test_run_role_at_injects_reference_ts(registered):
    from swing_trader.nodes.pipeline import SubPipelineRunner

    subs = Pipeline(_spec_15m())._extract_role_sub_specs("m")
    runner = SubPipelineRunner(
        subs,
        ExecutionContext(reference_time=date(2026, 8, 21), timeframe="15m"),
    )
    ts = datetime(2026, 8, 21, 10, 30)
    runner.run_role_at("발굴", date(2026, 8, 21), reference_ts=ts)
    assert CtxProbeSource.seen[-1].reference_ts == ts
    assert CtxProbeSource.seen[-1].timeframe == "15m"


def test_run_role_at_without_ts_stays_daily(registered):
    from swing_trader.nodes.pipeline import SubPipelineRunner

    spec = PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "src", "type": "ctx_probe_source", "params": {}},
                {"id": "m", "type": "dummy_meta", "params": {}},
            ],
            "edges": [{"source": "src", "target": "m"}],
        }
    )
    subs = Pipeline(spec)._extract_role_sub_specs("m")
    runner = SubPipelineRunner(subs, ExecutionContext())
    runner.run_role_at("발굴", date(2026, 8, 21))
    assert CtxProbeSource.seen[-1].reference_ts is None
    assert CtxProbeSource.seen[-1].timeframe == "D"
