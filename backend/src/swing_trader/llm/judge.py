"""ClaudeIssueJudge — claude -p issue_judge 어댑터 (6c, ADR 0009).

종목의 DART 공시(제목)를 LLM이 판단해 호재성 ``score_issue``(0~100)를 매긴다.
``IssueScoreNode``가 ExecutionContext로 주입받아 호출한다. ``--temperature``가 없어
결정성은 판단 캐시가 담당(캐시 = 백테스트 진실원본). subprocess는 ``runner`` 주입으로
격리(테스트는 fake stdout).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import pandas as pd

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

# 실증(ADR 0009): 제목만 주면 모델이 본문을 요구하며 50 보류 → "제목으로 판단"을 명시.
_SYSTEM_PROMPT = (
    "당신은 한국 주식 공시 분석가다. 주어진 DART 공시 제목 목록을 보고 이 종목의 향후 "
    "주가에 대한 호재성을 0~100 정수로 평가하라. 0=강한 악재(대규모 유상증자·감자·소송·"
    "실적 악화 등 하락 요인), 50=중립, 100=강한 호재(대규모 수주·자사주 취득·실적 개선 등 "
    "상승 요인). 공시 제목만으로 통상적 방향성을 판단하라 — 본문은 제공되지 않으며 제목의 "
    "일반적 의미로 충분하다. reasoning에 한국어로 근거를 간결히 쓰라."
)


class ClaudeIssueJudge:
    """DART 공시 제목 → claude -p 호재성 판단 → 0~100. ``runner``는 test 주입용."""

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

    def score(
        self, ticker: str, reference_time, disclosures: pd.DataFrame
    ) -> int:
        if len(disclosures) == 0:
            return _NEUTRAL  # 무이슈 = 호재성 중립 (LLM 호출 없이 단축)
        key = self._cache_key(ticker, reference_time, disclosures)
        cached = self._read_cache(key)
        if cached is not None:
            return cached  # 캐시 = 백테스트 진실원본 (재실행 재현성·호출 0)
        score = self._invoke_with_retry(ticker, reference_time, disclosures)
        self._write_cache(key, score)
        return score

    def _invoke_with_retry(self, ticker, reference_time, disclosures) -> int:
        # 일시 장애(rate-limit·네트워크)·파싱 실패를 재시도로 흡수, 소진 시 fail-fast.
        # 캐시로 성공분이 보존돼 재실행 시 실패분만 재시도 (ADR 0009).
        argv = self._build_argv(ticker, reference_time, disclosures)
        last_exc: Exception | None = None
        for _ in range(self._max_retries + 1):
            try:
                return self._parse_score(self._runner(argv))
            except Exception as e:  # noqa: BLE001 — subprocess·타임아웃·파싱 실패 재시도
                last_exc = e
        raise RuntimeError(
            f"issue_judge가 {ticker}에 대해 {self._max_retries + 1}회 시도 후 실패: "
            f"{last_exc}"
        ) from last_exc

    def _build_argv(self, ticker, reference_time, disclosures) -> list[str]:
        prompt = self._build_prompt(ticker, reference_time, disclosures)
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
        # cwd=임시 빈 디렉토리 → 이 저장소 CLAUDE.md/hooks 자동발견 회피(ADR 0009).
        # 글로벌 ~/.claude/CLAUDE.md는 argv의 --system-prompt 대체가 차단(실증).
        with tempfile.TemporaryDirectory() as cwd:
            proc = subprocess.run(  # noqa: S603 — argv는 내부 구성(claude -p)이라 신뢰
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

    def _build_prompt(self, ticker, reference_time, disclosures) -> str:
        lines = [f"종목 {ticker}, 기준 시점 {reference_time}의 공시:"]
        for _, row in disclosures.iterrows():
            lines.append(f"- {row['rcept_dt']}: {row['report_nm']}")
        return "\n".join(lines)

    def _parse_score(self, stdout: str) -> int:
        data = json.loads(stdout)
        return int(data["structured_output"]["score"])

    def _cache_key(self, ticker, reference_time, disclosures) -> str:
        # prompt가 ticker·reference_time·공시내용을 모두 운반 → model과 함께 해시.
        # seam(prompt·model)이 바뀌면 키가 달라져 옛 점수가 자동 무효화 (ADR 0009).
        prompt = self._build_prompt(ticker, reference_time, disclosures)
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
