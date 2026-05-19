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

    LISTING = pd.DataFrame(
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

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return self.LISTING.copy()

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

    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        sizes = {"005930": "large", "000660": "small"}
        rows = [
            {"ticker": t, "cap_size": sizes[t]} for t in tickers if t in sizes
        ]
        return pd.DataFrame(rows, columns=["ticker", "cap_size"])

    def get_business_days(self, start: date, end: date) -> list[date]:
        all_days = sorted({pd.Timestamp(d).date() for d in self.OHLCV["date"]})
        return [d for d in all_days if start <= d <= end]


def test_mvp0_three_node_pipeline_returns_breakout_only():
    register_all_nodes()

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="all_market_source"),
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
    context = ExecutionContext(
        data_source=_FakeDataSource(), reference_time=date(2026, 5, 14)
    )
    result = Pipeline(spec).run(context)

    tickers = [row["ticker"] for row in result.node_results["out"]]
    assert tickers == ["005930"]
    assert result.terminal_node_ids == ["out"]


def test_all_market_to_size_filter_recipe_keeps_large_only():
    """KOSPI200 대체 레시피 E2E: 전체시장 → 시가총액 규모(large) → 결과.
    (ADR 0004 2026-05-17 재개정 — KIS 벌크 top-N 불가, .mst 규모 분류 사용)"""
    register_all_nodes()

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="all_market_source"),
            NodeSpec(
                id="flt",
                type="market_cap_size_filter",
                params={"sizes": ["large"]},
            ),
            NodeSpec(id="out", type="result_list"),
        ],
        edges=[
            EdgeSpec(source="src", target="flt"),
            EdgeSpec(source="flt", target="out"),
        ],
    )
    context = ExecutionContext(
        data_source=_FakeDataSource(), reference_time=date(2026, 5, 14)
    )
    result = Pipeline(spec).run(context)

    # 005930=large 통과, 000660=small 탈락
    assert [r["ticker"] for r in result.node_results["out"]] == ["005930"]
    assert result.terminal_node_ids == ["out"]


# ─────────────────────────────────────────────────────────────────────
# MVP 2 작업 단위 3b — 전체시장 Source → Backtest 통합
# ─────────────────────────────────────────────────────────────────────


class _BacktestFakeDataSource(DataSource):
    """5영업일 OHLCV — visit/entry/exit 사이클 1회 검증용."""

    DATES = ["2026-05-08", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]

    LISTING = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )
    OHLCV = pd.DataFrame(
        _ohlcv_rows("005930", DATES, closes=[100, 100, 100, 110, 120])
        + _ohlcv_rows("000660", DATES, closes=[100, 100, 100, 105, 108])
    )

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return self.LISTING.copy()

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        df = self.OHLCV[self.OHLCV["ticker"].isin(tickers)].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        return self.LISTING[self.LISTING["ticker"].isin(tickers)].copy()

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        days = [pd.Timestamp(d).date() for d in self.DATES]
        return [d for d in days if start <= d <= end]


def test_all_market_source_to_backtest_produces_trade_history():
    """전체시장 Source → Trade(mode=백테스트) 메타 노드 — 라이브러리 등록 + 실제 sub-pipeline 재실행 통합."""
    register_all_nodes()

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="all_market_source"),
            NodeSpec(
                id="bt",
                type="trade",
                params={
                    "mode": "백테스트",
                    "start_date": "2026-05-12",
                    "end_date": "2026-05-12",
                    "max_positions": 2,
                    "hold_days": 1,
                },
            ),
        ],
        edges=[EdgeSpec(source="src", target="bt")],
    )
    context = ExecutionContext(
        data_source=_BacktestFakeDataSource(),
        reference_time=date(2026, 5, 12),
    )
    result = Pipeline(spec).run(context)

    # 005930/000660 모두 매수 → 1영업일 보유 → 5/14 종가 청산
    trades = result.node_results["bt"]
    assert {t["ticker"] for t in trades} == {"005930", "000660"}
    for t in trades:
        assert t["entry_date"] == date(2026, 5, 13)
        assert t["exit_date"] == date(2026, 5, 14)
        assert t["exit_reason"] == "time"
        assert t["hold_days"] == 1


def test_backtest_to_candle_chart_attaches_ohlcv_with_trade_markers():
    """전체시장 Source → Trade(mode=백테스트) → CandleChart — 거래내역에 OHLCV nested 컬럼이 결합되는지 확인.

    프론트는 ohlcv 컬럼이 있으면 차트 뷰로 분기하고, entry_date/exit_date 컬럼은 마커로 자동 매핑.
    """
    register_all_nodes()

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="all_market_source"),
            NodeSpec(
                id="bt",
                type="trade",
                params={
                    "mode": "백테스트",
                    "start_date": "2026-05-12",
                    "end_date": "2026-05-12",
                    "max_positions": 2,
                    "hold_days": 1,
                },
            ),
            NodeSpec(
                id="chart",
                type="candle_chart",
                params={"period_days": 5, "ma_periods": [3]},
            ),
        ],
        edges=[
            EdgeSpec(source="src", target="bt"),
            EdgeSpec(source="bt", target="chart"),
        ],
    )
    context = ExecutionContext(
        data_source=_BacktestFakeDataSource(),
        reference_time=date(2026, 5, 14),
    )
    result = Pipeline(spec).run(context)

    chart_rows = result.node_results["chart"]
    assert {row["ticker"] for row in chart_rows} == {"005930", "000660"}
    for row in chart_rows:
        # 거래 컬럼 보존 + ohlcv 추가
        assert "entry_date" in row
        assert "exit_date" in row
        assert "ohlcv" in row
        assert isinstance(row["ohlcv"], list)
        assert len(row["ohlcv"]) > 0
        first_bar = row["ohlcv"][0]
        assert {"date", "open", "high", "low", "close", "volume", "ma_3"}.issubset(
            first_bar.keys()
        )
