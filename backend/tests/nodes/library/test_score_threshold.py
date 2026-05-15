"""ScoreThresholdFilterNode 테스트 — 지정 컬럼 값이 임계 이상인 종목만 통과."""

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.filters import ScoreThresholdFilterNode


def test_score_threshold_metadata():
    assert ScoreThresholdFilterNode.category == NodeCategory.FILTER
    assert ScoreThresholdFilterNode.type_name == "score_threshold_filter"


def test_score_threshold_keeps_rows_at_or_above_threshold():
    df = pd.DataFrame(
        [
            {"ticker": "A", "score_volume": 80.0},
            {"ticker": "B", "score_volume": 40.0},
            {"ticker": "C", "score_volume": 60.0},
        ]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="score_volume", threshold=60.0)
    )
    out = node.run([df], ExecutionContext())
    assert set(out["ticker"]) == {"A", "C"}


def test_score_threshold_drops_rows_with_nan_score():
    # Score 노드가 데이터 부족 종목에 NaN을 채워주는 케이스 — 임계값 비교에서 자동 탈락
    df = pd.DataFrame(
        [
            {"ticker": "A", "score_volume": 80.0},
            {"ticker": "B", "score_volume": float("nan")},
            {"ticker": "C", "score_volume": 30.0},
        ]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="score_volume", threshold=50.0)
    )
    out = node.run([df], ExecutionContext())
    assert list(out["ticker"]) == ["A"]


def test_score_threshold_raises_on_missing_column():
    df = pd.DataFrame([{"ticker": "A"}])
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="score_volume", threshold=50.0)
    )
    with pytest.raises(NodeContractError, match="score_volume"):
        node.run([df], ExecutionContext())


def test_score_threshold_preserves_input_columns():
    # Filter 계약: 컬럼 보존
    df = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이", "score_volume": 80.0, "score_momentum": 50.0},
            {"ticker": "B", "name": "비", "score_volume": 30.0, "score_momentum": 70.0},
        ]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="score_volume", threshold=50.0)
    )
    out = node.run([df], ExecutionContext())
    assert list(out["ticker"]) == ["A"]
    assert set(out.columns) == {"ticker", "name", "score_volume", "score_momentum"}


def test_score_threshold_params_validation():
    # 빈 컬럼 이름 거부
    with pytest.raises(Exception):
        ScoreThresholdFilterNode.Params(column="", threshold=0.0)
