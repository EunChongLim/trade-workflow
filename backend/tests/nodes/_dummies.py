"""테스트 전용 더미 노드 모음. 실제 노드 구현체는 작업 단위 4에서 추가."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from swing_trader.nodes.base import (
    CombineNode,
    ExecutionContext,
    FilterNode,
    MetaNode,
    Node,
    OutputNode,
    ParamsBase,
    ScoreNode,
    SourceNode,
)


class DummySource(SourceNode):
    type_name = "dummy_source"
    display_name = "Dummy Source"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
                {"ticker": "035420", "name": "NAVER"},
            ]
        )


class DummySourceB(SourceNode):
    """DummySource와 다른 종목 집합 — 역할별 sub_spec 분리 검증용(발굴≠퇴출)."""

    type_name = "dummy_source_b"
    display_name = "Dummy Source B"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "068270", "name": "셀트리온"},
                {"ticker": "005380", "name": "현대차"},
            ]
        )


class DummyAddColumnParams(ParamsBase):
    column: str = "score_dummy"
    value: float = 1.0


class DummyAddColumn(ScoreNode):
    type_name = "dummy_add_column"
    display_name = "Dummy Add Column"
    Params = DummyAddColumnParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        out = df.copy()
        out[self.params.column] = self.params.value
        return out


class DummyDropRowsParams(ParamsBase):
    keep_top_n: int = Field(default=2, ge=0)


class DummyDropRows(FilterNode):
    type_name = "dummy_drop_rows"
    display_name = "Dummy Drop Rows"
    Params = DummyDropRowsParams

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        return df.head(self.params.keep_top_n).copy()


class DummyOutput(OutputNode):
    type_name = "dummy_output"
    display_name = "Dummy Output"
    Params = ParamsBase

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        # no-op; 베이스가 passthrough 처리
        pass


class DummyCombine(CombineNode):
    type_name = "dummy_combine"
    display_name = "Dummy Combine"
    Params = ParamsBase

    def _combine(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        return pd.concat(inputs, ignore_index=True)


class DummyFailing(FilterNode):
    type_name = "dummy_failing"
    display_name = "Dummy Failing"
    Params = ParamsBase

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        raise RuntimeError("boom")


class DummyMeta(MetaNode):
    """시점 재실행기 스텁 — sub-pipeline을 1회 재실행하고 그 terminal 결과에
    ``via_meta`` 마커를 붙여 반환. (메타가 상류를 재실행함을 공개 결과로 증명)

    실제 trade 메타노드처럼 전 timeframe 지원(엔진이 실행 봉 소비) — intraday
    스펙 테스트(ADR 0014 S5)가 메타 때문에 규칙 2에 걸리지 않게."""

    type_name = "dummy_meta"
    display_name = "Dummy Meta"
    Params = ParamsBase
    supported_timeframes = frozenset({"D", "5m", "15m", "30m", "60m"})
    data_timeframe = "execution"

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        r = sub_runner.run_at(context.now())
        rows = (
            r.node_results.get(r.terminal_node_ids[0], [])
            if r.terminal_node_ids
            else []
        )
        out = pd.DataFrame(rows)
        out["via_meta"] = True
        return out


class DummyRoleMeta(MetaNode):
    """역할별 sub_spec을 ``run_role_at``으로 실행해 각 역할 terminal 종목에
    ``role`` 마커를 붙여 합친다. (메타가 4역할 sub-pipeline을 구분해 받음을
    공개 결과로 증명 — ADR 0008 슬라이스 1)"""

    type_name = "dummy_role_meta"
    display_name = "Dummy Role Meta"
    Params = ParamsBase

    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        out: list[dict] = []
        for role in ("발굴", "퇴출", "타점", "청산"):
            r = sub_runner.run_role_at(role, context.now())
            rows = (
                r.node_results.get(r.terminal_node_ids[0], [])
                if r.terminal_node_ids
                else []
            )
            for row in rows:
                out.append({**row, "role": role})
        return pd.DataFrame(out, columns=["ticker", "name", "role"])


ALL_DUMMIES: list[type[Node]] = [
    DummySource,
    DummySourceB,
    DummyAddColumn,
    DummyDropRows,
    DummyOutput,
    DummyCombine,
    DummyFailing,
    DummyMeta,
    DummyRoleMeta,
]
