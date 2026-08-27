"""NaverNewsSource + ClaudeNewsJudge — fake 주입으로 네트워크·LLM 없이 검증."""

from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd

from swing_trader.data_sources.naver_news import ClaudeNewsJudge, NaverNewsSource

_NEWS_COLUMNS = ["ticker", "pub_date", "title", "link"]


def _news(rows):
    return pd.DataFrame(rows, columns=_NEWS_COLUMNS)


# ── NaverNewsSource ──────────────────────────────────────────────────────────


def test_navernews_calls_fetcher_per_ticker():
    fetch_calls: list[str] = []

    def fake_fetcher(query, display):
        fetch_calls.append(query)
        return []

    src = NaverNewsSource(fetcher=fake_fetcher)
    since = datetime(2024, 5, 31, 6, 0)
    until = datetime(2024, 6, 1, 0, 0)
    result = src.get_news(["005930", "000660"], since, until)

    assert len(fetch_calls) == 2
    assert set(_NEWS_COLUMNS) <= set(result.columns) or len(result) == 0


def test_navernews_filters_items_outside_date_window():
    """pubDate가 윈도 밖인 기사는 제외된다."""
    since = datetime(2024, 5, 31, 18, 0)
    until = datetime(2024, 6, 1, 0, 0)

    inside_dt = "Thu, 31 May 2024 20:00:00 +0900"
    outside_dt = "Thu, 31 May 2024 10:00:00 +0900"

    def fake_fetcher(query, display):
        return [
            {"pubDate": inside_dt, "title": "호재", "link": "http://a", "description": ""},
            {"pubDate": outside_dt, "title": "무관", "link": "http://b", "description": ""},
        ]

    src = NaverNewsSource(fetcher=fake_fetcher)
    result = src.get_news(["005930"], since, until)
    assert len(result) == 1
    assert result["title"].iloc[0] == "호재"


def test_navernews_returns_expected_columns():
    inside_dt = "Thu, 31 May 2024 20:00:00 +0900"

    def fake_fetcher(query, display):
        return [{"pubDate": inside_dt, "title": "삼성전자 뉴스", "link": "http://x", "description": "desc"}]

    src = NaverNewsSource(fetcher=fake_fetcher)
    result = src.get_news(["005930"], datetime(2024, 5, 31, 18, 0), datetime(2024, 6, 1, 0, 0))

    assert set(_NEWS_COLUMNS) <= set(result.columns)
    assert len(result) == 1
    assert result["ticker"].iloc[0] == "005930"


def test_navernews_empty_result_has_correct_columns():
    src = NaverNewsSource(fetcher=lambda q, d: [])
    result = src.get_news(["005930"], datetime(2024, 5, 31, 18, 0), datetime(2024, 6, 1, 0, 0))
    assert set(_NEWS_COLUMNS) <= set(result.columns)
    assert len(result) == 0


# ── ClaudeNewsJudge ──────────────────────────────────────────────────────────


def test_no_news_shortcuts_to_neutral_without_runner(tmp_path):
    calls: list = []

    def runner(argv):
        calls.append(argv)
        return ""

    judge = ClaudeNewsJudge(tmp_path, runner=runner)
    score = judge.score("005930", date(2024, 6, 1), _news([]))

    assert score == 50
    assert calls == []


def _ok_runner(score, reasoning="r"):
    def runner(argv):
        return json.dumps(
            {
                "type": "result",
                "is_error": False,
                "result": "free text",
                "structured_output": {"score": score, "reasoning": reasoning},
            }
        )

    return runner


def test_parses_score_from_runner_output(tmp_path):
    judge = ClaudeNewsJudge(tmp_path, runner=_ok_runner(75))
    news_df = _news(
        [{"ticker": "005930", "pub_date": datetime(2024, 5, 31, 20, 0), "title": "호재 뉴스", "link": "http://x"}]
    )
    score = judge.score("005930", date(2024, 6, 1), news_df)
    assert score == 75


def test_cache_prevents_rerun(tmp_path):
    calls: list = []

    def counting_runner(argv):
        calls.append(argv)
        return _ok_runner(60)(argv)

    judge = ClaudeNewsJudge(tmp_path, runner=counting_runner)
    news_df = _news(
        [{"ticker": "005930", "pub_date": datetime(2024, 5, 31, 20, 0), "title": "뉴스", "link": "http://x"}]
    )

    score1 = judge.score("005930", date(2024, 6, 1), news_df)
    score2 = judge.score("005930", date(2024, 6, 1), news_df)

    assert score1 == score2 == 60
    assert len(calls) == 1


def test_different_tickers_use_separate_cache_entries(tmp_path):
    judge = ClaudeNewsJudge(tmp_path, runner=_ok_runner(70))
    news_df = _news(
        [{"ticker": "005930", "pub_date": datetime(2024, 5, 31, 20, 0), "title": "뉴스", "link": "http://x"}]
    )
    s1 = judge.score("005930", date(2024, 6, 1), news_df)

    judge2 = ClaudeNewsJudge(tmp_path, runner=_ok_runner(40))
    news_df2 = _news(
        [{"ticker": "000660", "pub_date": datetime(2024, 5, 31, 20, 0), "title": "뉴스", "link": "http://x"}]
    )
    s2 = judge2.score("000660", date(2024, 6, 1), news_df2)

    assert s1 == 70
    assert s2 == 40
