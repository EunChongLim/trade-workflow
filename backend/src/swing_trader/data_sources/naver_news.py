"""NaverNewsSource — 네이버 뉴스 검색 API 어댑터 + ClaudeNewsJudge (6b).

종목 관련 최근 N시간 뉴스를 수집해 LLM 호재성 판단 → score_news (0~100).
인증: NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 환경변수.

엔드포인트 이중 지원(이슈 08, 2026-08-28): 네이버가 검색 API를 **API Hub**
(naverapihub.apigw.ntruss.com, X-NCP-APIGW-* 헤더)로 이관했고 구 개발자센터
엔드포인트(openapi.naver.com, X-Naver-Client-Id/Secret)는 기존 키로 아직
병존한다 — 실측: API Hub 키→신규 200/구 401, 개발자센터 키→구 200/신규 401.
파라미터·응답 구조는 동일해 인증만 다르다. 신규를 먼저 시도하고 401/403이면
구로 폴백, 성공한 쪽을 키 조합별로 기억한다(종목 루프에서 401 왕복 반복 방지).
ClaudeNewsJudge는 ClaudeIssueJudge(ADR 0009)와 동일 캐시 패턴 — 판단 캐시
키는 뉴스 제목 내용 기반이라 엔드포인트 교체와 무관(캐시 bump 불필요).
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

# 신규(API Hub) 우선 — 새로 발급되는 키는 이쪽이다. 구는 기존 키 폴백.
# https://api.ncloud-docs.com/docs/naver-api-hub-search-news
_APIHUB_SEARCH_URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"
_LEGACY_SEARCH_URL = "https://openapi.naver.com/v1/search/news.json"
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
        # 성공한 인증 체계 기억 — (키 조합) → "apihub" | "legacy". 백테스트는
        # 종목 루프라, 매 종목마다 실패 엔드포인트에 401 왕복을 반복하면
        # 그대로 지연이 된다. 키가 바뀌면(설정 핫 반영) 조합이 달라져 재탐색.
        self._known_scheme: tuple[tuple[str, str], str] | None = None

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

    _SCHEMES: dict[str, dict] = {
        "apihub": {
            "url": _APIHUB_SEARCH_URL,
            "headers": ("X-NCP-APIGW-API-KEY-ID", "X-NCP-APIGW-API-KEY"),
        },
        "legacy": {
            "url": _LEGACY_SEARCH_URL,
            "headers": ("X-Naver-Client-Id", "X-Naver-Client-Secret"),
        },
    }

    def _scheme_order(self, creds: tuple[str, str]) -> list[str]:
        # 기억한 체계를 앞에 — 단, 다른 쪽을 버리지는 않는다(키 revoke 등으로
        # 기억이 낡아도 폴백이 살아 있어야 한다).
        if self._known_scheme is not None and self._known_scheme[0] == creds:
            known = self._known_scheme[1]
            return [known] + [s for s in self._SCHEMES if s != known]
        return list(self._SCHEMES)

    def _fetch_live(self, query: str, display: int = 100) -> list[dict]:
        client_id = os.environ.get("NAVER_CLIENT_ID", "")
        client_secret = os.environ.get("NAVER_CLIENT_SECRET", "")
        if not client_id or not client_secret:
            raise DataSourceError(
                source="naver_news",
                query=query,
                cause=RuntimeError(
                    "NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 미설정 — "
                    "웹 설정의 API 키 표 또는 backend/.env 확인"
                ),
            )
        creds = (client_id, client_secret)
        rejected: list[str] = []
        for scheme in self._scheme_order(creds):
            spec = self._SCHEMES[scheme]
            id_header, secret_header = spec["headers"]
            resp = requests.get(
                spec["url"],
                params={"query": query, "display": display, "sort": "date"},
                headers={id_header: client_id, secret_header: client_secret},
                timeout=30,
            )
            if resp.status_code in (401, 403):
                # 이 키는 이 체계의 것이 아니다 — 다른 체계로 폴백.
                rejected.append(f"{scheme} {resp.status_code}")
                continue
            resp.raise_for_status()
            self._known_scheme = (creds, scheme)
            return resp.json().get("items", [])
        raise DataSourceError(
            source="naver_news",
            query=query,
            cause=RuntimeError(
                "네이버 뉴스 검색 인증 거부 — 신규 API Hub와 구 개발자센터 "
                f"엔드포인트 모두 거절({', '.join(rejected)}). 웹 설정의 "
                "NAVER_CLIENT_ID/NAVER_CLIENT_SECRET이 네이버 API Hub "
                "(또는 구 개발자센터)에서 발급된 짝이 맞는 키인지 확인"
            ),
        )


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
