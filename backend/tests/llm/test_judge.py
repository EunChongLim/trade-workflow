"""ClaudeIssueJudge — claude -p issue_judge 어댑터 (6c, ADR 0009).

subprocess(claude -p)는 ``runner`` Callable 주입으로 격리(fake stdout). 무이슈
단축·판단 캐시·캐시 무효화·fail-fast·출력 파싱을 LLM 없이 검증.
"""

from __future__ import annotations

import json
from datetime import date

import pandas as pd
import pytest

from swing_trader.llm.judge import ClaudeIssueJudge

_DISCLOSURE_COLUMNS = ["ticker", "rcept_dt", "report_nm", "rcept_no"]


def _disclosures(rows):
    return pd.DataFrame(rows, columns=_DISCLOSURE_COLUMNS)


def test_no_disclosures_shortcuts_to_neutral_50_without_runner(tmp_path):
    calls = []

    def runner(argv):
        calls.append(argv)
        return ""

    judge = ClaudeIssueJudge(tmp_path, runner=runner)
    score = judge.score("005930", date(2024, 6, 1), _disclosures([]))

    assert score == 50  # 무이슈 = 호재성 중립
    assert calls == []  # LLM 호출 없음 (비용·시간 절감)


def _ok_runner(score, reasoning="r"):
    """실증한 claude -p --output-format json stdout을 흉내내는 fake."""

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


def test_parses_score_from_structured_output_key(tmp_path):
    captured = []

    def runner(argv):
        captured.append(argv)
        return _ok_runner(85)(argv)

    judge = ClaudeIssueJudge(tmp_path, runner=runner)
    disc = _disclosures(
        [
            {
                "ticker": "005930",
                "rcept_dt": date(2024, 3, 15),
                "report_nm": "주요사항보고서(유상증자결정)",
                "rcept_no": "r1",
            }
        ]
    )
    score = judge.score("005930", date(2024, 6, 1), disc)

    assert score == 85  # structured_output.score (자유 result 아님)
    assert len(captured) == 1  # 공시 있으면 runner 1회 호출


def _one_disclosure():
    return _disclosures(
        [
            {
                "ticker": "005930",
                "rcept_dt": date(2024, 3, 15),
                "report_nm": "주요사항보고서(유상증자결정)",
                "rcept_no": "r1",
            }
        ]
    )


def test_score_cached_to_disk_across_instances(tmp_path):
    calls = []

    def runner(argv):
        calls.append(argv)
        return _ok_runner(70)(argv)

    disc = _one_disclosure()
    ClaudeIssueJudge(tmp_path, runner=runner).score("005930", date(2024, 6, 1), disc)
    assert len(calls) == 1  # 첫 호출 — LLM 1회

    def boom(argv):
        raise AssertionError("디스크 캐시 hit이어야 — runner 호출 금지")

    # 새 인스턴스 = 백테스트 재실행. 디스크 캐시에서 hit → 재현성·호출 0.
    s = ClaudeIssueJudge(tmp_path, runner=boom).score(
        "005930", date(2024, 6, 1), disc
    )
    assert s == 70


def test_invokes_claude_p_with_isolation_flags(tmp_path):
    captured = {}

    def runner(argv):
        captured["argv"] = argv
        return _ok_runner(60)(argv)

    ClaudeIssueJudge(tmp_path, runner=runner, model="claude-sonnet-4-6").score(
        "005930", date(2024, 6, 1), _one_disclosure()
    )
    argv = captured["argv"]

    assert argv[0] == "claude"
    assert "-p" in argv
    assert "--model" in argv and "claude-sonnet-4-6" in argv
    assert "--output-format" in argv and "json" in argv
    assert "--json-schema" in argv  # 구조화 출력 강제
    assert "--system-prompt" in argv  # 글로벌 CLAUDE.md 차단 (append 아닌 대체)
    assert "--tools" in argv  # 도구 격리
    assert "--no-session-persistence" in argv


def test_cache_invalidated_when_system_prompt_changes(tmp_path):
    disc = _one_disclosure()
    ClaudeIssueJudge(tmp_path, runner=_ok_runner(70), system_prompt="old 기준").score(
        "005930", date(2024, 6, 1), disc
    )
    # 시스템 프롬프트(판단 기준) 변경 = seam → 옛 점수 무효화, runner 재산출 (ADR 0009)
    s = ClaudeIssueJudge(tmp_path, runner=_ok_runner(20), system_prompt="new 기준").score(
        "005930", date(2024, 6, 1), disc
    )
    assert s == 20  # 옛 70 캐시 hit 아님


def test_raises_after_retries_exhausted(tmp_path):
    calls = []

    def boom(argv):
        calls.append(1)
        raise RuntimeError("subprocess died")

    judge = ClaudeIssueJudge(tmp_path, runner=boom, max_retries=2)
    with pytest.raises(RuntimeError):
        judge.score("005930", date(2024, 6, 1), _one_disclosure())

    assert len(calls) == 3  # 최초 1 + 재시도 2 (일시 장애 흡수 시도 후 fail-fast)


def test_retries_then_succeeds(tmp_path):
    attempts = []

    def flaky(argv):
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("transient")
        return _ok_runner(80)(argv)

    judge = ClaudeIssueJudge(tmp_path, runner=flaky, max_retries=2)
    score = judge.score("005930", date(2024, 6, 1), _one_disclosure())

    assert score == 80  # 3번째 성공 (일시 장애 흡수)
    assert len(attempts) == 3
