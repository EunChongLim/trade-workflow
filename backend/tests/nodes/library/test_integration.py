"""MVP 0 작업 단위 4 의미 검증 — 노드 3개로 파이프라인 실행 (FakeDataSource 기반).

작업 단위 7의 진짜 E2E (UI 포함)는 별도. 본 테스트는 백엔드 측 통합만.
"""

from datetime import date

import pandas as pd

from swing_trader.data_sources import DataSource
from swing_trader.nodes import (
    EdgeSpec,
    ExecutionContext,
    NodeSpec,
    Pipeline,
    PipelineSpec,
)
from swing_trader.nodes.library import filters as filters_module
from swing_trader.nodes.library import register_all_nodes


def _ohlcv_rows(ticker: str, dates: list[str], closes: list[float]) -> list[dict]:
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "open": c,
            "high": c + 2,
            "low": c - 2,
            "close": c,
            "volume": 0,
        }
        for d, c in zip(dates, closes)
    ]


class _FakeDataSource(DataSource):
    """2종목 시나리오: 005930은 박스권 돌파, 000660은 미돌파."""

    KOSPI200 = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )
    OHLCV = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 110],  # 직전 3일 high.max=102 → 105 미만 임계 통과
        )
        + _ohlcv_rows(
            "000660",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[200, 210, 215, 208, 211],  # 임계 미달
        )
    )

    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        return self.KOSPI200.copy()

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        return self.OHLCV[self.OHLCV["ticker"].isin(tickers)].copy()

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError


def test_mvp0_three_node_pipeline_returns_breakout_only(monkeypatch):
    register_all_nodes()
    monkeypatch.setattr(filters_module, "_today", lambda: date(2026, 5, 14))

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="kospi200_source"),
            NodeSpec(
                id="flt",
                type="box_breakout_filter",
                params={"box_period": 3, "breakout_pct": 5.0},
            ),
            NodeSpec(id="out", type="result_list"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="out"),
        ],
    )
    context = ExecutionContext(data_source=_FakeDataSource())
    result = Pipeline(spec).run(context)

    tickers = [row["ticker"] for row in result.node_results["out"]]
    assert tickers == ["005930"]
    assert result.terminal_node_ids == ["out"]
