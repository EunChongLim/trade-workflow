"""Source 카테고리 노드 구현체."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, ParamsBase, SourceNode


class KOSPI200SourceNode(SourceNode):
    """코스피200 지수 구성 종목 전체를 시작 집합으로 출력하는 Source.

    입력이 없고, 기준 시점의 코스피200 편입 종목(ticker·name)을 내보낸다.
    대형주 위주 발굴 파이프라인의 출발점으로 사용한다.
    """

    type_name = "kospi200_source"
    display_name = "코스피200"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        return context.data_source.get_kospi200()


class CustomTickersSourceParams(ParamsBase):
    tickers: list[str] = Field(
        min_length=1, description="시작 종목으로 사용할 ticker 리스트"
    )


class CustomTickersSourceNode(SourceNode):
    """사용자가 직접 입력한 ticker 리스트를 시작점으로. ``DataSource.get_ticker_names``로 name 채움.

    DataSource가 모르는 ticker는 결과에 포함하되 name은 빈 문자열.
    """

    type_name = "custom_tickers_source"
    display_name = "사용자 정의 종목"
    Params = CustomTickersSourceParams

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        names_df = context.data_source.get_ticker_names(self.params.tickers)
        name_map = dict(zip(names_df["ticker"], names_df["name"]))
        rows = [{"ticker": t, "name": name_map.get(t, "")} for t in self.params.tickers]
        return pd.DataFrame(rows, columns=["ticker", "name"])


class AllMarketSourceParams(ParamsBase):
    include_kosdaq: bool = Field(
        default=False,
        description="True면 KOSPI + KOSDAQ 전체, False면 KOSPI만",
    )


class AllMarketSourceNode(SourceNode):
    """``DataSource.get_all_tickers``로 전체 시장 종목을 가져온다."""

    type_name = "all_market_source"
    display_name = "전체 시장"
    Params = AllMarketSourceParams

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        return context.data_source.get_all_tickers(
            include_kosdaq=self.params.include_kosdaq,
        )
