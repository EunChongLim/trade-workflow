"""AI 실행 모드 잠금 — 주체와 무관하게 백테스트만.

owner_only_violation_message는 소유자에게 None을 돌려준다("실운영 차단은
노드 안이 판정한다"). AI는 소유자 세션에서 도는 대리인이라 그 가드로는
모의계좌 주문이 통과한다. 그래서 결론이 다른 판정자가 따로 필요하다.
"""

from swing_trader.nodes import PipelineSpec, ai_run_violation_message


def _spec(mode: str) -> PipelineSpec:
    return PipelineSpec(
        nodes=[
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            },
            {"id": "t", "type": "trade", "params": {"mode": mode}},
        ],
        edges=[{"source": "src", "target": "t"}],
    )


def test_backtest_spec_passes():
    assert ai_run_violation_message(_spec("백테스트")) is None


def test_paper_trading_spec_is_refused():
    msg = ai_run_violation_message(_spec("실테스트"))
    assert msg is not None
    assert "실테스트" in msg
    assert "t" in msg


def test_live_trading_spec_is_refused():
    assert ai_run_violation_message(_spec("실운영")) is not None


def test_spec_without_trade_node_passes():
    spec = PipelineSpec(
        nodes=[
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            }
        ],
        edges=[],
    )
    assert ai_run_violation_message(spec) is None


def test_missing_mode_defaults_to_backtest_and_passes():
    spec = PipelineSpec(
        nodes=[{"id": "t", "type": "trade", "params": {}}], edges=[]
    )
    assert ai_run_violation_message(spec) is None


def test_disabled_node_is_still_judged():
    # 우회는 실행기가 해석하는 값이다. 여기서 봐주면 "우회로 표시했다가
    # 곧바로 해제"가 통과 경로가 된다 (owner_only_trade_nodes와 같은 이유).
    spec = PipelineSpec(
        nodes=[
            {
                "id": "t",
                "type": "trade",
                "params": {"mode": "실테스트"},
                "disabled": True,
            }
        ],
        edges=[],
    )
    assert ai_run_violation_message(spec) is not None
