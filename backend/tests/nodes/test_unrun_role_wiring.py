"""무인(실테스트) 경로가 실행하지 않는 역할 배선 탐지 (감사 P1 #9).

``SubPipelineRunner.run_at``은 발굴 역할 하나만 돌린다 — 타점·퇴출·청산 포트에
배선한 노드는 실테스트에서 조용히 무시된다. ``unrun_role_wiring``이 그 스펙을
찾아 활성화 경계(`api/autotrade.py`)가 거부한다.
"""

from __future__ import annotations

import pytest

from swing_trader.nodes.pipeline import (
    DISCOVERY_ROLE,
    ROLE_ONLY_NODE_TYPES,
    UNRUN_PAPER_ROLES,
    EdgeSpec,
    NodeSpec,
    PipelineSpec,
    format_unrun_role_wiring,
    paper_trade_node_ids,
    unrun_role_wiring,
)
from swing_trader.nodes.library import ALL_LIBRARY_NODES

_PAPER = {"mode": "실테스트", "max_positions": 1, "stop_loss_pct": 0.05}


def _spec(nodes, edges) -> PipelineSpec:
    return PipelineSpec(nodes=nodes, edges=edges)


def test_unrun_roles_are_every_role_but_discovery():
    # 새 역할이 생기면 자동으로 "미실행"에 들어간다 — 실테스트가 실제로 그
    # 역할을 돌리게 될 때 명시적으로 빼는 것이 안전한 방향이다.
    assert DISCOVERY_ROLE not in UNRUN_PAPER_ROLES
    assert UNRUN_PAPER_ROLES == {"퇴출", "타점", "청산"}


def test_role_only_node_types_all_exist_in_library():
    # 타입 이름이 바뀌면 이 집합이 조용히 "아무것도 안 잡는 방어"가 된다 —
    # 실재하는 노드 타입임을 라이브러리로 못 박는다.
    known = {cls.type_name for cls in ALL_LIBRARY_NODES}
    assert ROLE_ONLY_NODE_TYPES <= known


def test_discovery_only_paper_spec_has_no_violation():
    spec = _spec(
        [
            NodeSpec(id="src", type="custom_tickers_source",
                     params={"tickers": ["005930"]}),
            NodeSpec(id="tr", type="trade", params=_PAPER),
        ],
        [EdgeSpec(source="src", target="tr")],
    )
    assert unrun_role_wiring(spec) == []


@pytest.mark.parametrize("role", sorted(UNRUN_PAPER_ROLES))
def test_role_port_wiring_into_paper_trade_is_flagged(role):
    spec = _spec(
        [
            NodeSpec(id="src", type="custom_tickers_source",
                     params={"tickers": ["005930"]}),
            NodeSpec(id="wl", type="watchlist_source"),
            NodeSpec(id="tr", type="trade", params=_PAPER),
        ],
        [
            EdgeSpec(source="src", target="tr"),
            EdgeSpec(source="wl", target="tr", target_port=role),
        ],
    )
    found = unrun_role_wiring(spec)
    assert [(v.node_id, v.role) for v in found] == [("wl", role)]
    assert role in format_unrun_role_wiring(found)


def test_role_only_node_flattened_into_discovery_is_still_flagged():
    # 프론트 buildPipelineSpec은 target_port를 싣지 않는다 — 역할 배선이 발굴로
    # 납작해져도 역할 전용 노드는 상류에 남는다. 그 형태까지 잡아야 방어가 된다.
    spec = _spec(
        [
            NodeSpec(id="pos", type="positions_source"),
            NodeSpec(id="liq", type="liquidation_signal",
                     params={"stop_loss_pct": 0.05}),
            NodeSpec(id="tr", type="trade", params=_PAPER),
        ],
        [
            EdgeSpec(source="pos", target="liq"),
            EdgeSpec(source="liq", target="tr"),  # target_port 없음 = 발굴
        ],
    )
    found = unrun_role_wiring(spec)
    assert {v.node_id for v in found} == {"pos", "liq"}
    assert all(v.role is None for v in found)


def test_backtest_spec_with_full_role_wiring_is_untouched():
    # 분석 평면은 4역할을 전부 실행한다 — 여기서 아무것도 막지 않는다.
    spec = _spec(
        [
            NodeSpec(id="src", type="custom_tickers_source",
                     params={"tickers": ["005930"]}),
            NodeSpec(id="pos", type="positions_source"),
            NodeSpec(id="liq", type="liquidation_signal",
                     params={"stop_loss_pct": 0.05}),
            NodeSpec(id="bt", type="trade", params={"mode": "백테스트"}),
        ],
        [
            EdgeSpec(source="src", target="bt"),
            EdgeSpec(source="pos", target="liq"),
            EdgeSpec(source="liq", target="bt", target_port="청산"),
        ],
    )
    assert unrun_role_wiring(spec) == []
    assert paper_trade_node_ids(spec) == set()


def test_role_only_node_outside_paper_upstream_is_not_flagged():
    # 실테스트 Trade의 상류가 아니면 무인 경로가 그 노드를 지나지 않는다 —
    # 같은 캔버스의 백테스트 가지까지 끌어다 막지 않는다.
    spec = _spec(
        [
            NodeSpec(id="src", type="custom_tickers_source",
                     params={"tickers": ["005930"]}),
            NodeSpec(id="pos", type="positions_source"),
            NodeSpec(id="liq", type="liquidation_signal",
                     params={"stop_loss_pct": 0.05}),
            NodeSpec(id="bt", type="trade", params={"mode": "백테스트"}),
            NodeSpec(id="tr", type="trade", params=_PAPER),
        ],
        [
            EdgeSpec(source="src", target="tr"),
            EdgeSpec(source="pos", target="liq"),
            EdgeSpec(source="liq", target="bt", target_port="청산"),
        ],
    )
    assert unrun_role_wiring(spec) == []
