"""NewsScoreNode — Naver 뉴스 → LLM 판단(news_judge) → score_news (6b).

news_source·news_judge는 ExecutionContext duck-typed 주입(fake). 네트워크·LLM 호출 없이
데이터 흐름·lookback 윈도·컬럼 계약을 검증.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.news_score import NewsScoreNode

_NEWS_COLUMNS = ["ticker", "pub_date", "title", "link"]


class _FakeCtx:
    """ExecutionContext duck-type — news_source/news_judge 주입용."""

    def __init__(self, *, news_source=None, news_judge=None, reference_time=None):
        self.news_source = news_source
        self.news_judge = news_judge
        self.reference_time = reference_time

    def now(self) -> date:
        return self.reference_time if self.reference_time is not None else date.today()


class _FakeNewsSource:
    def __init__(self, by_ticker: dict):
        self._by = by_ticker
        self.calls: list = []

    def get_news(self, tickers, since_dt, until_dt) -> pd.DataFrame:
        self.calls.append((tuple(tickers), since_dt, until_dt))
        rows = []
        for t in tickers:
            for item in self._by.get(t, []):
                rows.append({"ticker": t, "pub_date": item[0], "title": item[1], "link": item[2]})
        return pd.DataFrame(rows, columns=_NEWS_COLUMNS) if rows else pd.DataFrame(columns=_NEWS_COLUMNS)


class _FakeJudge:
    def __init__(self, scores: dict):
        self._scores = scores
        self.calls: list = []

    def score(self, ticker, reference_time, news: pd.DataFrame) -> int:
        self.calls.append((ticker, reference_time, len(news)))
        return self._scores.get(ticker, 50)


def _input(tickers):
    return pd.DataFrame({"ticker": list(tickers)})


def test_metadata():
    assert NewsScoreNode.category == NodeCategory.SCORE
    assert NewsScoreNode.type_name == "news_score"


def test_requires_news_source_and_judge():
    node = NewsScoreNode(NewsScoreNode.Params())
    ctx = ExecutionContext(reference_time=date(2024, 6, 1))
    with pytest.raises((ValueError, RuntimeError)):
        node.run([_input(["005930"])], ctx)


def test_scores_from_judge_over_lookback_window():
    news = _FakeNewsSource(
        {
            "005930": [(datetime(2024, 5, 31, 20, 0), "삼성전자 대규모 수주", "http://n1")],
            "000660": [],
        }
    )
    judge = _FakeJudge({"005930": 80, "000660": 30})
    ctx = _FakeCtx(
        news_source=news, news_judge=judge, reference_time=date(2024, 6, 1)
    )

    out = NewsScoreNode(NewsScoreNode.Params(lookback_hours=18)).run(
        [_input(["005930", "000660"])], ctx
    )

    scores = dict(zip(out["ticker"], out["score_news"]))
    assert scores["005930"] == 80.0
    assert scores["000660"] == 30.0

    # lookback 윈도 검증 — until - since == 18시간
    (_, since_dt, until_dt), = news.calls
    assert until_dt.date() == date(2024, 6, 1)
    assert until_dt - since_dt == timedelta(hours=18)

    # 입력 컬럼 보존 + score_news 추가
    assert "ticker" in out.columns
    assert "score_news" in out.columns


def test_empty_input_returns_empty():
    news = _FakeNewsSource({})
    judge = _FakeJudge({})
    ctx = _FakeCtx(news_source=news, news_judge=judge, reference_time=date(2024, 6, 1))
    out = NewsScoreNode(NewsScoreNode.Params()).run([_input([])], ctx)
    assert len(out) == 0
    assert "score_news" in out.columns


def test_supported_timeframes_includes_intraday():
    assert "D" in NewsScoreNode.supported_timeframes
    assert "15m" in NewsScoreNode.supported_timeframes
