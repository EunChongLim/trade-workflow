"""Combine 카테고리 노드 구현체.

현재는 단일 ``SetCombineNode`` + ``mode`` 파라미터로 4가지 집합 연산
(AND/OR/DIFFERENCE/XOR)을 제공한다.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd

from ..base import ALL_TIMEFRAMES, CombineNode, ExecutionContext, ParamsBase
from ..errors import NodeContractError


class SetCombineParams(ParamsBase):
    mode: Literal["AND", "OR", "DIFFERENCE", "XOR"]


class SetCombineNode(CombineNode):
    """N개 입력을 ``mode``에 따라 ticker 기준 집합 연산으로 결합.

    - ``AND``: 모든 입력에 있는 ticker만 (inner)
    - ``OR``: 어느 한쪽이라도 있는 ticker (outer)
    - ``DIFFERENCE``: 2-입력 한정. 첫 번째 - 두 번째
    - ``XOR``: 2-입력 한정. 대칭차 (union - intersection)

    컬럼 충돌은 첫 번째 입력 우선.
    """

    type_name = "set_combine"
    display_name = "조합"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = SetCombineParams

    def _combine(
        self, inputs: list[pd.DataFrame], context: ExecutionContext
    ) -> pd.DataFrame:
        mode = self.params.mode
        if mode == "AND":
            common: set[str] = set(inputs[0]["ticker"])
            for df in inputs[1:]:
                common &= set(df["ticker"])
            return _merge_left_precedence(inputs, common)
        if mode == "OR":
            return _union_left_precedence(inputs)
        if mode == "DIFFERENCE":
            if len(inputs) != 2:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=(
                        f"DIFFERENCE mode requires exactly 2 inputs, got {len(inputs)}"
                    ),
                )
            left, right = inputs
            return left[~left["ticker"].isin(right["ticker"])].reset_index(drop=True)
        if mode == "XOR":
            if len(inputs) != 2:
                raise NodeContractError(
                    type_name=self.type_name,
                    message=f"XOR mode requires exactly 2 inputs, got {len(inputs)}",
                )
            left, right = inputs
            intersect = set(left["ticker"]) & set(right["ticker"])
            unioned = _union_left_precedence(inputs)
            return unioned[~unioned["ticker"].isin(intersect)].reset_index(drop=True)
        raise NodeContractError(
            type_name=self.type_name, message=f"Unsupported mode: {mode!r}"
        )


def _merge_left_precedence(
    inputs: list[pd.DataFrame], tickers: set[str]
) -> pd.DataFrame:
    """``tickers`` 부분집합으로 필터링하면서 컬럼 합집합 (충돌 시 첫 번째 입력 우선)."""
    result = inputs[0][inputs[0]["ticker"].isin(tickers)].copy()
    for df in inputs[1:]:
        extra_cols = [c for c in df.columns if c != "ticker" and c not in result.columns]
        if not extra_cols:
            continue
        right = df[df["ticker"].isin(tickers)][["ticker"] + extra_cols]
        result = result.merge(right, on="ticker", how="left")
    return result


def _union_left_precedence(inputs: list[pd.DataFrame]) -> pd.DataFrame:
    """ticker 합집합 + 컬럼 합집합. 충돌 컬럼/행은 첫 번째 입력 우선."""
    result = inputs[0].copy()
    seen = set(result["ticker"])
    for df in inputs[1:]:
        new_mask = ~df["ticker"].isin(seen)
        if new_mask.any():
            # 새 ticker 행만 append — 기존 컬럼 기준으로 정렬 (누락 컬럼은 NaN)
            new_rows = df[new_mask].reindex(columns=result.columns)
            result = pd.concat([result, new_rows], ignore_index=True)
            seen |= set(df.loc[new_mask, "ticker"])
        # 추가 컬럼만 merge (left에 없는 컬럼)
        extra_cols = [c for c in df.columns if c != "ticker" and c not in result.columns]
        if extra_cols:
            right = df[["ticker"] + extra_cols]
            result = result.merge(right, on="ticker", how="left")
    return result.reset_index(drop=True)
