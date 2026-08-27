"""swing-trader 노드 라이브러리 — MVP 0의 3개 노드부터 점진적 확장."""

from ..registry import register_node
from .candle_chart import CandleChartOutputNode
from .combines import SetCombineNode
from .filters import (
    BollingerBreakoutFilterNode,
    BoxBreakoutFilterNode,
    ForeignNetBuyFilterNode,
    GoldenCrossFilterNode,
    InstitutionNetBuyFilterNode,
    ListedPeriodFilterNode,
    MarketCapRangeFilterNode,
    MarketCapSizeFilterNode,
    MarketTrendFilterNode,
    MovingAverageAlignedFilterNode,
    MovingAverageSlopeFilterNode,
    NDayHighFilterNode,
    OverheatFilterNode,
    PriceVsMovingAverageFilterNode,
    RSIRangeFilterNode,
    ScoreThresholdFilterNode,
    SectorMomentumFilterNode,
    SectorTrendFilterNode,
    TradingValueThresholdFilterNode,
    VolumeSurgeFilterNode,
)
from .intraday import (
    IntradayVolumeSurgeFilterNode,
    OpeningRangeBreakoutFilterNode,
    VWAPPullbackFilterNode,
)
from .issue import IssueScoreNode
from .news_score import NewsScoreNode
from .liquidation import LiquidationSignalNode
from .notify import TelegramNotifyOutputNode
from .outputs import ExcelDownloadOutputNode, ResultListOutputNode
from .persist import DiscoveryPersistOutputNode
from .stock_detail_card import StockDetailCardOutputNode
from .scores import (
    DemandScoreNode,
    MomentumScoreNode,
    RegimeWeightScoreNode,
    RelativeStrengthScoreNode,
    SizeWeightScoreNode,
    TotalScoreNode,
    VolatilityRatioScoreNode,
    VolatilityScoreNode,
    VolumeScoreNode,
)
from .sources import (
    AllMarketSourceNode,
    CustomTickersSourceNode,
    PositionsSourceNode,
    WatchlistSourceNode,
)
from .trade import TradeNode

ALL_LIBRARY_NODES = [
    CustomTickersSourceNode,
    AllMarketSourceNode,
    WatchlistSourceNode,
    PositionsSourceNode,
    BoxBreakoutFilterNode,
    VolumeSurgeFilterNode,
    ForeignNetBuyFilterNode,
    InstitutionNetBuyFilterNode,
    MovingAverageAlignedFilterNode,
    MovingAverageSlopeFilterNode,
    NDayHighFilterNode,
    PriceVsMovingAverageFilterNode,
    OverheatFilterNode,
    MarketCapRangeFilterNode,
    MarketCapSizeFilterNode,
    MarketTrendFilterNode,
    SectorMomentumFilterNode,
    SectorTrendFilterNode,
    VolumeScoreNode,
    MomentumScoreNode,
    RelativeStrengthScoreNode,
    VolatilityScoreNode,
    VolatilityRatioScoreNode,
    SizeWeightScoreNode,
    RegimeWeightScoreNode,
    DemandScoreNode,
    TotalScoreNode,
    IssueScoreNode,
    NewsScoreNode,
    ScoreThresholdFilterNode,
    TradingValueThresholdFilterNode,
    RSIRangeFilterNode,
    GoldenCrossFilterNode,
    BollingerBreakoutFilterNode,
    ListedPeriodFilterNode,
    # intraday 전용 (ADR 0014 S4) — 분봉 그래프에서만 유효 (규칙 2가 D 거부)
    IntradayVolumeSurgeFilterNode,
    VWAPPullbackFilterNode,
    OpeningRangeBreakoutFilterNode,
    SetCombineNode,
    ResultListOutputNode,
    ExcelDownloadOutputNode,
    CandleChartOutputNode,
    StockDetailCardOutputNode,
    TelegramNotifyOutputNode,
    DiscoveryPersistOutputNode,
    LiquidationSignalNode,
    TradeNode,
]


def register_all_nodes() -> None:
    """모든 라이브러리 노드를 글로벌 레지스트리에 등록.

    FastAPI 시동 시 한 번 호출. 테스트는 매 테스트마다 clear_registry 후
    필요하면 다시 호출한다 (conftest.py의 fixture가 격리 보장).
    """
    for cls in ALL_LIBRARY_NODES:
        register_node(cls)


__all__ = [
    "ALL_LIBRARY_NODES",
    "AllMarketSourceNode",
    "TradeNode",
    "BollingerBreakoutFilterNode",
    "BoxBreakoutFilterNode",
    "CandleChartOutputNode",
    "CustomTickersSourceNode",
    "DemandScoreNode",
    "DiscoveryPersistOutputNode",
    "ExcelDownloadOutputNode",
    "ForeignNetBuyFilterNode",
    "GoldenCrossFilterNode",
    "InstitutionNetBuyFilterNode",
    "IssueScoreNode",
    "NewsScoreNode",
    "ListedPeriodFilterNode",
    "LiquidationSignalNode",
    "MarketCapRangeFilterNode",
    "MarketCapSizeFilterNode",
    "MarketTrendFilterNode",
    "MomentumScoreNode",
    "MovingAverageAlignedFilterNode",
    "MovingAverageSlopeFilterNode",
    "NDayHighFilterNode",
    "OverheatFilterNode",
    "PositionsSourceNode",
    "PriceVsMovingAverageFilterNode",
    "RegimeWeightScoreNode",
    "RelativeStrengthScoreNode",
    "RSIRangeFilterNode",
    "ResultListOutputNode",
    "ScoreThresholdFilterNode",
    "SectorMomentumFilterNode",
    "SectorTrendFilterNode",
    "SetCombineNode",
    "SizeWeightScoreNode",
    "StockDetailCardOutputNode",
    "TelegramNotifyOutputNode",
    "TotalScoreNode",
    "TradingValueThresholdFilterNode",
    "VolatilityRatioScoreNode",
    "VolatilityScoreNode",
    "VolumeScoreNode",
    "VolumeSurgeFilterNode",
    "WatchlistSourceNode",
    "register_all_nodes",
]
