"""메타노드 4역할 sub-pipeline 분리 (ADR 0008 슬라이스 1).

``EdgeSpec.target_port``로 메타노드 진입 엣지를 역할별(발굴/퇴출/타점/청산)로
구분하고, ``SubPipelineRunner``가 역할별 sub_spec을 ``run_role_at``으로 실행한다.
행위는 ``Pipeline.run`` 공개 결과로만 검증.
"""

from __future__ import annotations

import pytest

from swing_trader.nodes.pipeline import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
from swing_trader.nodes.registry import clear_registry, register_node

from ._dummies import DummyRoleMeta, DummySource, DummySourceB


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    for n in (DummySource, DummySourceB, DummyRoleMeta):
        register_node(n)
    yield
    clear_registry()


def test_meta_receives_role_separated_subspecs():
    # disc → meta (발굴, 기본 포트) / exit_src --[target_port=퇴출]--> meta.
    # 메타가 두 역할 sub_spec을 구분해 받아 각각 다른 종목 집합을 실행한다.
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="disc", type="dummy_source"),
            NodeSpec(id="exit_src", type="dummy_source_b"),
            NodeSpec(id="meta", type="dummy_role_meta"),
        ],
        edges=[
            EdgeSpec(source="disc", target="meta"),
            EdgeSpec(source="exit_src", target="meta", target_port="퇴출"),
        ],
    )
    result = Pipeline(spec).run()

    rows = result.node_results["meta"]
    by_role: dict[str, set[str]] = {}
    for r in rows:
        by_role.setdefault(r["role"], set()).add(r["ticker"])

    assert by_role.get("발굴") == {"005930", "000660", "035420"}
    assert by_role.get("퇴출") == {"068270", "005380"}


def test_run_role_at_preserves_injected_adapters():
    # ROOT CAUSE 회귀 (ADR 0009): 메타노드 sub-pipeline ctx가 base_context의
    # disclosure_source/issue_judge를 보존하는가. 화이트리스트식 ExecutionContext
    # 재구성이 새 주입 필드를 누락시켜 issue_score가 백테스트(메타 경유)에서만 터졌다.
    from datetime import date

    import pandas as pd

    from swing_trader.nodes.base import ExecutionContext
    from swing_trader.nodes.library.issue import IssueScoreNode
    from swing_trader.nodes.pipeline import SubPipelineRunner

    register_node(IssueScoreNode)

    class _FakeDisc:
        def get_disclosures(self, tickers, start, end):
            return pd.DataFrame(
                columns=["ticker", "rcept_dt", "report_nm", "rcept_no"]
            )

    class _FakeJudge:
        def score(self, ticker, reference_time, disclosures):
            return 77

    sub_spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="iss", type="issue_score"),
        ],
        edges=[EdgeSpec(source="src", target="iss")],
    )
    base = ExecutionContext(
        disclosure_source=_FakeDisc(), issue_judge=_FakeJudge()
    )
    runner = SubPipelineRunner({"발굴": sub_spec}, base)

    # 미보존(화이트리스트 버그)이면 issue_score가 RuntimeError로 죽는다.
    result = runner.run_role_at("발굴", date(2024, 6, 1))
    rows = result.node_results["iss"]
    assert rows  # DummySource가 종목을 방출
    assert all(r["score_issue"] == 77 for r in rows)
