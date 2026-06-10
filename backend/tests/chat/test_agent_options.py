"""ClaudeAgentAdapter._build_options() 단위 테스트 (ADR 0010 코드 리뷰 픽스).

라이브 SDK 호출 없이 옵션 객체만 검사 — ClaudeSDKClient 기동 불필요.
검증 항목:
  C2: tools=[] (내장 도구 전면 비활성), strict_mcp_config=True
  C2: allowed_tools 정확히 mcp__st__{6개}
  C1: os.environ에 ANTHROPIC_API_KEY 없음 (프로세스 환경에서 제거)
  기타: model·system_prompt 전달, resume 파일 있을 때/없을 때
"""

from __future__ import annotations

import os

import pytest

from swing_trader.chat.agent import ClaudeAgentAdapter, _MCP_SERVER_ALIAS
from swing_trader.chat.tools import TOOL_NAMES


@pytest.fixture()
def adapter(tmp_path, svc):
    """ClaudeAgentAdapter 인스턴스 — 실제 MCP 서버 포함."""
    return ClaudeAgentAdapter(svc, model="claude-sonnet-4-6", state_dir=tmp_path / "chat")


# ── C2: 내장 도구 차단 ───────────────────────────────────────────────────────

def test_build_options_tools_empty(adapter):
    """tools=[] — 내장 Bash/Read/Write/Edit 전면 비활성."""
    opts = adapter._build_options()
    assert opts.tools == [], f"내장 도구가 비활성화되지 않음: {opts.tools}"


def test_build_options_strict_mcp_config(adapter):
    """strict_mcp_config=True — 글로벌 MCP 서버 세션 로드 차단."""
    opts = adapter._build_options()
    assert opts.strict_mcp_config is True


def test_build_options_allowed_tools_exactly_six_mcp(adapter):
    """allowed_tools == mcp__st__{TOOL_NAMES} 정확히 6개."""
    opts = adapter._build_options()
    expected = {f"mcp__{_MCP_SERVER_ALIAS}__{n}" for n in TOOL_NAMES}
    assert set(opts.allowed_tools) == expected
    assert len(opts.allowed_tools) == 6


# ── C1: OAuth 강제 — 프로세스 환경에서 키 제거 ────────────────────────────

def test_anthropic_api_key_removed_from_environ(tmp_path, svc, monkeypatch):
    """__init__ 후 os.environ에 ANTHROPIC_API_KEY 없음."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-should-be-removed")
    _adapter = ClaudeAgentAdapter(svc, model="claude-sonnet-4-6", state_dir=tmp_path / "chat2")
    assert "ANTHROPIC_API_KEY" not in os.environ


# ── model·system_prompt 전달 ────────────────────────────────────────────────

def test_build_options_model(adapter):
    opts = adapter._build_options()
    assert opts.model == "claude-sonnet-4-6"


def test_build_options_system_prompt_not_empty(adapter):
    opts = adapter._build_options()
    assert opts.system_prompt and len(opts.system_prompt) > 20


# ── resume: 파일 없을 때 / 있을 때 ─────────────────────────────────────────

def test_build_options_resume_none_when_no_file(adapter):
    """session_id 파일 없으면 resume=None → 새 세션."""
    opts = adapter._build_options()
    assert opts.resume is None


def test_build_options_resume_loaded_when_file_exists(adapter):
    """session_id 파일 있으면 resume에 해당 값이 전달된다."""
    adapter._save_session_id("sess-abc123")
    opts = adapter._build_options()
    assert opts.resume == "sess-abc123"


# ── state_dir 절대화 ────────────────────────────────────────────────────────

def test_state_dir_is_absolute(adapter):
    """state_dir가 절대경로로 저장된다 (resume 세션 키가 cwd에 묶이지 않도록)."""
    assert adapter._state_dir.is_absolute()
