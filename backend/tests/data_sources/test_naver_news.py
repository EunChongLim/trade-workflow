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


# ── _fetch_live — 신규 API Hub / 구 개발자센터 이중 지원 (이슈 08) ───────────
# 네이버가 검색 API를 API Hub(naverapihub.apigw.ntruss.com, X-NCP-APIGW-* 헤더)로
# 이관 — 구 엔드포인트(openapi.naver.com)도 기존 키로는 아직 200이라 병존 중.
# 실측(2026-08-28): API Hub 키→신규 200/구 401, 개발자센터 키→구 200/신규 401.
# 파라미터·응답 구조는 동일하므로 인증 시도 순서만 다루면 된다.

_APIHUB_URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"
_LEGACY_URL = "https://openapi.naver.com/v1/search/news.json"


class _FakeResponse:
    def __init__(self, status_code, items=None):
        self.status_code = status_code
        self._items = items or []

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"{self.status_code} Client Error")

    def json(self):
        return {"items": self._items}


def _fake_get(routes, calls):
    """routes: url → status(또는 (status, items)). 호출 기록은 calls에 쌓는다."""

    def fake(url, *, params=None, headers=None, timeout=None):
        calls.append({"url": url, "headers": headers, "params": params})
        spec = routes[url]
        if isinstance(spec, tuple):
            return _FakeResponse(spec[0], spec[1])
        return _FakeResponse(spec)

    return fake


def _set_keys(monkeypatch, cid="apihub-key-id", secret="apihub-key-secret-40chars"):
    monkeypatch.setenv("NAVER_CLIENT_ID", cid)
    monkeypatch.setenv("NAVER_CLIENT_SECRET", secret)


def test_fetch_live_tries_apihub_first_with_ncp_headers(monkeypatch):
    _set_keys(monkeypatch)
    calls: list[dict] = []
    monkeypatch.setattr(
        "swing_trader.data_sources.naver_news.requests.get",
        _fake_get({_APIHUB_URL: (200, [{"title": "t"}])}, calls),
    )
    items = NaverNewsSource()._fetch_live("005930")

    assert items == [{"title": "t"}]
    assert [c["url"] for c in calls] == [_APIHUB_URL]
    assert calls[0]["headers"]["X-NCP-APIGW-API-KEY-ID"] == "apihub-key-id"
    assert calls[0]["headers"]["X-NCP-APIGW-API-KEY"] == "apihub-key-secret-40chars"


def test_fetch_live_falls_back_to_legacy_on_401(monkeypatch):
    """구 개발자센터 키 — API Hub가 401이면 구 엔드포인트·구 헤더로 폴백."""
    _set_keys(monkeypatch, cid="legacy-id", secret="legacy-sec")
    calls: list[dict] = []
    monkeypatch.setattr(
        "swing_trader.data_sources.naver_news.requests.get",
        _fake_get({_APIHUB_URL: 401, _LEGACY_URL: (200, [{"title": "L"}])}, calls),
    )
    items = NaverNewsSource()._fetch_live("005930")

    assert items == [{"title": "L"}]
    assert [c["url"] for c in calls] == [_APIHUB_URL, _LEGACY_URL]
    assert calls[1]["headers"]["X-Naver-Client-Id"] == "legacy-id"
    assert calls[1]["headers"]["X-Naver-Client-Secret"] == "legacy-sec"


def test_fetch_live_remembers_working_scheme(monkeypatch):
    """폴백으로 성공한 뒤에는 같은 키로 매 종목 401 왕복을 반복하지 않는다 —
    백테스트는 종목 루프라 실패 엔드포인트 재시도가 그대로 지연이 된다."""
    _set_keys(monkeypatch, cid="legacy-id", secret="legacy-sec")
    calls: list[dict] = []
    monkeypatch.setattr(
        "swing_trader.data_sources.naver_news.requests.get",
        _fake_get({_APIHUB_URL: 401, _LEGACY_URL: (200, [])}, calls),
    )
    src = NaverNewsSource()
    src._fetch_live("005930")
    src._fetch_live("000660")

    assert [c["url"] for c in calls] == [_APIHUB_URL, _LEGACY_URL, _LEGACY_URL]


def test_fetch_live_raises_clear_error_when_both_reject(monkeypatch):
    from swing_trader.data_sources.errors import DataSourceError

    _set_keys(monkeypatch, cid="wrong", secret="wrong")
    calls: list[dict] = []
    monkeypatch.setattr(
        "swing_trader.data_sources.naver_news.requests.get",
        _fake_get({_APIHUB_URL: 401, _LEGACY_URL: 401}, calls),
    )
    try:
        NaverNewsSource()._fetch_live("005930")
        raise AssertionError("DataSourceError가 나야 한다")
    except DataSourceError as e:
        msg = str(e)
        assert "API Hub" in msg
        assert "401" in msg


def test_fetch_live_missing_keys_raises_without_network(monkeypatch):
    from swing_trader.data_sources.errors import DataSourceError

    monkeypatch.delenv("NAVER_CLIENT_ID", raising=False)
    monkeypatch.delenv("NAVER_CLIENT_SECRET", raising=False)
    calls: list[dict] = []
    monkeypatch.setattr(
        "swing_trader.data_sources.naver_news.requests.get", _fake_get({}, calls)
    )
    try:
        NaverNewsSource()._fetch_live("005930")
        raise AssertionError("DataSourceError가 나야 한다")
    except DataSourceError:
        pass
    assert calls == []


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
