"""Combine 카테고리 노드 테스트.

단일 ``SetCombineNode`` + ``mode`` 파라미터로 AND/OR/DIFFERENCE/XOR 집합 연산을 수행.
"""

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.combines import SetCombineNode


def test_set_combine_metadata():
    assert SetCombineNode.category == NodeCategory.COMBINE
    assert SetCombineNode.type_name == "set_combine"


def test_set_combine_and_mode_keeps_intersecting_tickers():
    df1 = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}])
    df2 = pd.DataFrame([{"ticker": "B"}, {"ticker": "C"}, {"ticker": "D"}])

    node = SetCombineNode(SetCombineNode.Params(mode="AND"))
    out = node.run([df1, df2], ExecutionContext())

    assert set(out["ticker"]) == {"B", "C"}


def test_set_combine_and_unions_columns_with_left_precedence():
    # 두 입력의 컬럼 합집합 보존. 충돌하는 'name' 컬럼은 left(df1) 값 우선.
    # 추가 컬럼 score_momentum은 df2에서 가져옴.
    df1 = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이-1", "score_volume": 80.0},
            {"ticker": "B", "name": "비-1", "score_volume": 60.0},
        ]
    )
    df2 = pd.DataFrame(
        [
            {"ticker": "B", "name": "비-2", "score_momentum": 90.0},
            {"ticker": "C", "name": "씨-2", "score_momentum": 70.0},
        ]
    )

    node = SetCombineNode(SetCombineNode.Params(mode="AND"))
    out = node.run([df1, df2], ExecutionContext())

    assert list(out["ticker"]) == ["B"]
    assert list(out["name"]) == ["비-1"]  # left 우선
    assert list(out["score_volume"]) == [60.0]
    assert list(out["score_momentum"]) == [90.0]


def test_set_combine_or_mode_unions_tickers():
    df1 = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    df2 = pd.DataFrame([{"ticker": "B"}, {"ticker": "C"}])

    node = SetCombineNode(SetCombineNode.Params(mode="OR"))
    out = node.run([df1, df2], ExecutionContext())

    assert set(out["ticker"]) == {"A", "B", "C"}


def test_set_combine_or_mode_unions_columns_with_left_precedence():
    # OR: ticker 합집합. 컬럼 합집합 + left 우선.
    # B는 양쪽에 있음 → df1의 행 사용 + df2의 추가 컬럼(score_momentum) 보충
    # A는 df1에만 → df2 컬럼은 NaN
    # C는 df2에만 → df1 컬럼은 NaN
    df1 = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이-1", "score_volume": 80.0},
            {"ticker": "B", "name": "비-1", "score_volume": 60.0},
        ]
    )
    df2 = pd.DataFrame(
        [
            {"ticker": "B", "name": "비-2", "score_momentum": 90.0},
            {"ticker": "C", "name": "씨-2", "score_momentum": 70.0},
        ]
    )

    node = SetCombineNode(SetCombineNode.Params(mode="OR"))
    out = node.run([df1, df2], ExecutionContext())

    by_ticker = out.set_index("ticker")
    assert set(by_ticker.index) == {"A", "B", "C"}
    # B는 left 우선
    assert by_ticker.loc["B", "name"] == "비-1"
    assert by_ticker.loc["B", "score_volume"] == 60.0
    assert by_ticker.loc["B", "score_momentum"] == 90.0  # df2의 추가 컬럼
    # A는 df1만
    assert by_ticker.loc["A", "name"] == "에이-1"
    assert by_ticker.loc["A", "score_volume"] == 80.0
    assert pd.isna(by_ticker.loc["A", "score_momentum"])
    # C는 df2만
    assert by_ticker.loc["C", "name"] == "씨-2"
    assert pd.isna(by_ticker.loc["C", "score_volume"])
    assert by_ticker.loc["C", "score_momentum"] == 70.0


def test_set_combine_difference_mode_keeps_only_left_minus_right():
    df1 = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이"},
            {"ticker": "B", "name": "비"},
            {"ticker": "C", "name": "씨"},
        ]
    )
    df2 = pd.DataFrame([{"ticker": "B"}, {"ticker": "D"}])

    node = SetCombineNode(SetCombineNode.Params(mode="DIFFERENCE"))
    out = node.run([df1, df2], ExecutionContext())

    assert list(out["ticker"]) == ["A", "C"]
    assert list(out["name"]) == ["에이", "씨"]
    # df2의 추가 컬럼은 결과에 포함되지 않음 (DIFFERENCE는 left 컬럼만 유지)
    assert set(out.columns) == {"ticker", "name"}


def test_set_combine_difference_mode_rejects_more_than_two_inputs():
    df = pd.DataFrame([{"ticker": "A"}])
    node = SetCombineNode(SetCombineNode.Params(mode="DIFFERENCE"))
    with pytest.raises(NodeContractError, match="DIFFERENCE"):
        node.run([df, df, df], ExecutionContext())


def test_set_combine_xor_mode_keeps_only_exclusive_tickers():
    # B는 양쪽에 있어 제외 — A(df1만), C(df2만)만 남음
    df1 = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이"},
            {"ticker": "B", "name": "비"},
        ]
    )
    df2 = pd.DataFrame(
        [
            {"ticker": "B", "score": 90.0},
            {"ticker": "C", "score": 70.0},
        ]
    )

    node = SetCombineNode(SetCombineNode.Params(mode="XOR"))
    out = node.run([df1, df2], ExecutionContext())

    by_ticker = out.set_index("ticker")
    assert set(by_ticker.index) == {"A", "C"}
    # A는 df1만 → name 있고 score는 NaN
    assert by_ticker.loc["A", "name"] == "에이"
    assert pd.isna(by_ticker.loc["A", "score"])
    # C는 df2만 → name은 NaN, score는 70
    assert pd.isna(by_ticker.loc["C", "name"])
    assert by_ticker.loc["C", "score"] == 70.0


def test_set_combine_xor_mode_rejects_more_than_two_inputs():
    df = pd.DataFrame([{"ticker": "A"}])
    node = SetCombineNode(SetCombineNode.Params(mode="XOR"))
    with pytest.raises(NodeContractError, match="XOR"):
        node.run([df, df, df], ExecutionContext())


def test_set_combine_and_supports_three_or_more_inputs():
    df1 = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}])
    df2 = pd.DataFrame([{"ticker": "B"}, {"ticker": "C"}, {"ticker": "D"}])
    df3 = pd.DataFrame([{"ticker": "B"}, {"ticker": "C"}, {"ticker": "E"}])

    node = SetCombineNode(SetCombineNode.Params(mode="AND"))
    out = node.run([df1, df2, df3], ExecutionContext())
    assert set(out["ticker"]) == {"B", "C"}


def test_set_combine_or_supports_three_or_more_inputs():
    df1 = pd.DataFrame([{"ticker": "A"}])
    df2 = pd.DataFrame([{"ticker": "B"}])
    df3 = pd.DataFrame([{"ticker": "C"}])

    node = SetCombineNode(SetCombineNode.Params(mode="OR"))
    out = node.run([df1, df2, df3], ExecutionContext())
    assert set(out["ticker"]) == {"A", "B", "C"}


def test_set_combine_rejects_invalid_mode():
    with pytest.raises(Exception):  # pydantic ValidationError
        SetCombineNode.Params(mode="INVALID")
