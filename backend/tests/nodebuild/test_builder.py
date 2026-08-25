"""ClaudeNodeBuilder — claude -p 빌더 어댑터 (runner 주입 격리, ADR 0009 패턴)."""

from types import SimpleNamespace

import pytest

from swing_trader.nodebuild.builder import ClaudeNodeBuilder, build_prompt


def _capture_runner(returncode=0, stderr=""):
    calls = []

    def runner(argv, *, cwd, timeout):
        calls.append({"argv": argv, "cwd": cwd, "timeout": timeout})
        return SimpleNamespace(returncode=returncode, stdout="done", stderr=stderr)

    runner.calls = calls
    return runner


def test_build_spawns_claude_in_worktree(tmp_path):
    runner = _capture_runner()
    builder = ClaudeNodeBuilder(model="claude-sonnet-4-6", timeout_sec=123, runner=runner)
    builder.build(tmp_path, "## 요구사항", retry_context=None)
    call = runner.calls[0]
    assert call["argv"][0] == "claude"
    assert "-p" in call["argv"]
    assert "--model" in call["argv"]
    assert "claude-sonnet-4-6" in call["argv"]
    assert "--dangerously-skip-permissions" in call["argv"]
    assert call["cwd"] == tmp_path  # worktree가 곧 격리 경계 — cwd 필수
    assert call["timeout"] == 123


def test_nonzero_exit_raises(tmp_path):
    builder = ClaudeNodeBuilder(
        model="m", timeout_sec=1, runner=_capture_runner(returncode=2, stderr="크래시")
    )
    with pytest.raises(RuntimeError, match="크래시"):
        builder.build(tmp_path, "req", retry_context=None)


def test_build_prompt_contains_requirement_and_rules():
    prompt = build_prompt("## 뉴스 노드 요구사항", retry_context=None)
    assert "## 뉴스 노드 요구사항" in prompt
    assert "nodes/library" in prompt  # 허용 경로 안내
    assert "테스트" in prompt  # TDD 규약
    assert "커밋" in prompt


def test_build_prompt_includes_retry_context():
    prompt = build_prompt("req", retry_context="FAILED test_x - boom")
    assert "FAILED test_x - boom" in prompt
    assert build_prompt("req", retry_context=None).find("boom") == -1
