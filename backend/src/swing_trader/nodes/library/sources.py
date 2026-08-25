"""Source 카테고리 노드 구현체."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, ParamsBase, SourceNode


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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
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
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = AllMarketSourceParams

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        if context.data_source is None:
            raise RuntimeError(
                f"{self.type_name} requires DataSource via ExecutionContext.data_source"
            )
        return context.data_source.get_all_tickers(
            include_kosdaq=self.params.include_kosdaq,
        )


class WatchlistSourceNode(SourceNode):
    """엔진이 주입한 현재 watchlist(관심종목)를 방출 (ADR 0008 슬라이스 1).

    외부 데이터가 아니라 Trade 메타노드(엔진)가 퇴출·타점 역할 sub-pipeline
    실행 직전 ``ExecutionContext.watchlist``로 주입한 상태를 DataFrame으로 낸다.
    주입이 없으면(watchlist 비어있음) ticker 컬럼만 가진 빈 DataFrame —
    노드는 stateless를 유지하고 상태 이월은 엔진이 맡는다.
    """

    type_name = "watchlist_source"
    display_name = "관심종목 (watchlist)"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        items = context.watchlist or ()
        if not items:
            return pd.DataFrame(columns=["ticker", "name", "register_date"])
        return pd.DataFrame(list(items))


class PositionsSourceNode(SourceNode):
    """엔진이 주입한 현재 보유 포지션을 방출 (ADR 0008 슬라이스 1).

    청산 역할 sub-pipeline의 입력원 — Trade 메타노드가 ``ExecutionContext.positions``
    로 주입한다(백테스트=시뮬 상태, 실거래=KIS 잔고 진실원본). 주입이 없으면
    ticker 컬럼만 가진 빈 DataFrame.
    """

    type_name = "positions_source"
    display_name = "보유 포지션 (positions)"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "none"
    Params = ParamsBase

    def _produce(self, context: ExecutionContext) -> pd.DataFrame:
        items = context.positions or ()
        if not items:
            return pd.DataFrame(columns=["ticker", "qty", "avg_price"])
        return pd.DataFrame(list(items))
