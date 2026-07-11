"""ClaudeAuthService — 상태 확인·장기 토큰·로그인 창 (.scratch/ai-panel-conversations/04).

runner/spawner 주입으로 실 CLI 없이 검증 (ADR 0009 fake 격리 패턴).
"""
import os

import pytest

from swing_trader.chat.auth import ClaudeAuthService


class FakeRun:
    """runner 주입 — (exit_code, output) 스크립트 재생."""

    def __init__(self, exit_code: int, output: str):
        self.exit_code = exit_code
        self.output = output
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append(cmd)
        return self.exit_code, self.output


@pytest.fixture(autouse=True)
def _clean_env():
    """테스트 간 env 오염 방지."""
    saved = os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    yield
    if saved is None:
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    else:
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = saved


# ── 상태 확인 ────────────────────────────────────────────────────────────────

def test_status_connected(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"))
    out = svc.status()
    assert out["connected"] is True
    assert out["token_saved"] is False


def test_status_not_logged_in(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(1, "Not logged in · Please run /login"))
    out = svc.status()
    assert out["connected"] is False
    assert "로그인" in out["detail"]


def test_status_expired_credentials(tmp_path):
    svc = ClaudeAuthService(
        tmp_path,
        runner=FakeRun(1, 'Failed to authenticate. API Error: 401 {"type":"error"}'),
    )
    out = svc.status()
    assert out["connected"] is False
    assert "만료" in out["detail"] or "무효" in out["detail"]


def test_status_cli_missing(tmp_path):
    def boom(cmd, timeout):
        raise FileNotFoundError("claude 없음")

    svc = ClaudeAuthService(tmp_path, runner=boom)
    out = svc.status()
    assert out["connected"] is False
    assert "CLI" in out["detail"]


# ── 장기 토큰 저장/삭제 — env 즉시 반영 ────────────────────────────────────

def test_save_token_persists_and_sets_env(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"))
    svc.save_token("sk-ant-oat01-abc")
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-abc"
    assert svc.status()["token_saved"] is True
    # 새 인스턴스(재기동)가 파일에서 env 복원
    os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN")
    svc2 = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"))
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-abc"
    assert svc2.status()["token_saved"] is True


def test_save_token_rejects_blank_or_whitespace(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"))
    with pytest.raises(ValueError):
        svc.save_token("  ")
    with pytest.raises(ValueError):
        svc.save_token("has space")


def test_clear_token_removes_file_and_env(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"))
    svc.save_token("sk-ant-oat01-abc")
    svc.clear_token()
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
    assert svc.status()["token_saved"] is False


# ── 로그인 창 — spawner 주입, mode 화이트리스트 ─────────────────────────────

def test_open_login_window_modes(tmp_path):
    spawned: list[str] = []
    svc = ClaudeAuthService(
        tmp_path, runner=FakeRun(0, "ok"), spawner=spawned.append
    )
    svc.open_login_window("login")
    svc.open_login_window("setup-token")
    assert len(spawned) == 2
    assert "claude" in spawned[0] and "setup-token" not in spawned[0]
    assert "claude setup-token" in spawned[1]


def test_open_login_window_rejects_unknown_mode(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(0, "ok"), spawner=lambda c: None)
    with pytest.raises(ValueError):
        svc.open_login_window("evil; rm -rf /")
