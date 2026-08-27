"""NaverNewsSource — 네이버 뉴스 검색 API 어댑터 + ClaudeNewsJudge (6b).

종목 관련 최근 N시간 뉴스를 수집해 LLM 호재성 판단 → score_news (0~100).
인증: NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 환경변수.
ClaudeNewsJudge는 ClaudeIssueJudge(ADR 0009)와 동일 캐시 패턴.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import pandas as pd
import requests

from .errors import DataSourceError

_NAVER_SEARCH_URL = "https://openapi.naver.com/v1/search/news.json"
_NEWS_COLUMNS = ["ticker", "pub_date", "title", "link"]
_NEUTRAL = 50
_TIMEOUT_SEC = 120

_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer", "minimum": 0, "maximum": 100},
        "reasoning": {"type": "string"},
    },
    "required": ["score", "reasoning"],
}

_SYSTEM_PROMPT = (
    "당신은 한국 주식 뉴스 분석가다. 주어진 종목 관련 뉴스 기사 제목 목록을 보고 "
    "이 종목의 향후 주가에 대한 호재성을 0~100 정수로 평가하라. "
    "0=강한 악재(실적 악화·대규모 소송·유상증자·경영진 비리 등), 50=중립, "
    "100=강한 호재(대규모 수주·자사주 취득·실적 개선·합병 시너지 등). "
    "뉴스 제목만으로 통상적 방향성을 판단하라 — 본문은 제공되지 않으며 제목의 "
    "일반적 의미로 충분하다. reasoning에 한국어로 근거를 간결히 쓰라."
)


class NaverNewsSource:
    """네이버 뉴스 검색 API로 종목별 최근 기사를 수집. ``fetcher``는 test 주입용."""

    def __init__(
        self, *, fetcher: Callable[[str, int], list[dict]] | None = None
    ) -> None:
        self._fetcher = fetcher if fetcher is not None else self._fetch_live

    def get_news(
        self, tickers: list[str], since_dt: datetime, until_dt: datetime
    ) -> pd.DataFrame:
        """종목별 [since_dt, until_dt] 뉴스. 컬럼: ticker/pub_date/title/link."""
        rows: list[dict] = []
        for ticker in tickers:
            for item in self._fetcher(ticker, 100):
                pub_dt = self._parse_pub_date(item.get("pubDate", ""))
                if pub_dt is None:
                    continue
                if not (since_dt <= pub_dt <= until_dt):
                    continue
                rows.append(
                    {
                        "ticker": ticker,
                        "pub_date": pub_dt,
                        "title": self._strip_bold(item.get("title", "")),
                        "link": item.get("link", ""),
                    }
                )
        if rows:
            return pd.DataFrame(rows, columns=_NEWS_COLUMNS)
        return pd.DataFrame(columns=_NEWS_COLUMNS)

    def _parse_pub_date(self, raw: str) -> datetime | None:
        try:
            return parsedate_to_datetime(raw).replace(tzinfo=None)
        except Exception:  # noqa: BLE001
            return None

    def _strip_bold(self, text: str) -> str:
        return text.replace("<b>", "").replace("</b>", "")

    def _fetch_live(self, query: str, display: int = 100) -> list[dict]:
        client_id = os.environ.get("NAVER_CLIENT_ID", "")
        client_secret = os.environ.get("NAVER_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            raise DataSourceError(
                source="naver_news",
                query=query,
                cause=RuntimeError(
                    "NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 미설정 — backend/.env 확인"
                ),
            )
        resp = requests.get(
            _NAVER_SEARCH_URL,
            params={"query": query, "display": display, "sort": "date"},
            headers={
                "X-Naver-Client-Id": client_id,
                "X-Naver-Client-Secret": client_secret,
            },
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("items", [])


class ClaudeNewsJudge:
    """뉴스 기사 제목 → claude -p 호재성 판단 → 0~100. ``runner``는 test 주입용."""

    def __init__(
        self,
        cache_dir,
        *,
        runner: Callable[[list[str]], str] | None = None,
        model: str = "claude-sonnet-4-6",
        system_prompt: str = _SYSTEM_PROMPT,
        schema: dict | None = None,
        max_retries: int = 2,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._runner = runner if runner is not None else self._run_claude_live
        self._model = model
        self._system_prompt = system_prompt
        self._schema = schema if schema is not None else _SCHEMA
        self._max_retries = max_retries

    def score(self, ticker: str, reference_time, news: pd.DataFrame) -> int:
        if len(news) == 0:
            return _NEUTRAL  # 뉴스 없음 = 중립 (LLM 호출 없이 단축)
        key = self._cache_key(ticker, reference_time, news)
        cached = self._read_cache(key)
        if cached is not None:
            return cached
        score = self._invoke_with_retry(ticker, reference_time, news)
        self._write_cache(key, score)
        return score

    def _invoke_with_retry(self, ticker, reference_time, news) -> int:
        argv = self._build_argv(ticker, reference_time, news)
        last_exc: Exception | None = None
        for _ in range(self._max_retries + 1):
            try:
                return self._parse_score(self._runner(argv))
            except Exception as e:  # noqa: BLE001
                last_exc = e
        raise RuntimeError(
            f"news_judge가 {ticker}에 대해 {self._max_retries + 1}회 시도 후 실패: "
            f"{last_exc}"
        ) from last_exc

    def _build_argv(self, ticker, reference_time, news) -> list[str]:
        prompt = self._build_prompt(ticker, reference_time, news)
        return [
            "claude",
            "-p",
            prompt,
            "--model",
            self._model,
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(self._schema),
            "--system-prompt",
            self._system_prompt,
            "--tools",
            "",
            "--disable-slash-commands",
            "--no-session-persistence",
        ]

    def _run_claude_live(self, argv: list[str]) -> str:
        with tempfile.TemporaryDirectory() as cwd:
            proc = subprocess.run(  # noqa: S603
                argv,
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_TIMEOUT_SEC,
            )
        if proc.returncode != 0:
            raise RuntimeError(
                f"claude -p 실패 (exit {proc.returncode}): {(proc.stderr or '')[:500]}"
            )
        return proc.stdout

    def _build_prompt(self, ticker, reference_time, news) -> str:
        lines = [f"종목 {ticker}, 기준 시점 {reference_time}의 뉴스:"]
        for _, row in news.iterrows():
            lines.append(f"- {row['pub_date']}: {row['title']}")
        return "\n".join(lines)

    def _parse_score(self, stdout: str) -> int:
        data = json.loads(stdout)
        return int(data["structured_output"]["score"])

    def _cache_key(self, ticker, reference_time, news) -> str:
        prompt = self._build_prompt(ticker, reference_time, news)
        payload = json.dumps(
            {
                "model": self._model,
                "system_prompt": self._system_prompt,
                "schema": self._schema,
                "prompt": prompt,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self._cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> int | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            return int(json.loads(path.read_text(encoding="utf-8"))["score"])
        except (ValueError, KeyError, OSError):
            return None

    def _write_cache(self, key: str, score: int) -> None:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache_path(key).write_text(
            json.dumps({"score": score}), encoding="utf-8"
        )
