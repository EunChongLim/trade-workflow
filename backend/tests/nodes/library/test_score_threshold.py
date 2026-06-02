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


def test_score_threshold_lte_keeps_rows_at_or_below():
    """comparison=lte면 threshold 이하 통과 (변동성 수축 — ADR 0008 슬라이스 2)."""
    df = pd.DataFrame(
        [
            {"ticker": "A", "score_volatility_ratio": 0.6},
            {"ticker": "B", "score_volatility_ratio": 1.2},
            {"ticker": "C", "score_volatility_ratio": 0.8},
        ]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(
            column="score_volatility_ratio", threshold=0.8, comparison="lte"
        )
    )
    out = node.run([df], ExecutionContext())
    assert set(out["ticker"]) == {"A", "C"}  # 0.8 이하만


def test_score_threshold_lte_drops_nan():
    """lte도 NaN은 자동 탈락 (gte와 동형)."""
    df = pd.DataFrame(
        [
            {"ticker": "A", "s": 0.5},
            {"ticker": "B", "s": float("nan")},
        ]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="s", threshold=0.8, comparison="lte")
    )
    out = node.run([df], ExecutionContext())
    assert list(out["ticker"]) == ["A"]


def test_score_threshold_default_comparison_is_gte():
    """comparison 미지정 = gte (기존 동작 후방호환)."""
    df = pd.DataFrame(
        [{"ticker": "A", "s": 80.0}, {"ticker": "B", "s": 40.0}]
    )
    node = ScoreThresholdFilterNode(
        ScoreThresholdFilterNode.Params(column="s", threshold=60.0)
    )
    out = node.run([df], ExecutionContext())
    assert list(out["ticker"]) == ["A"]
