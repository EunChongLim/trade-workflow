"""ClaudeAuthService — 2단 상태 확인·장기 토큰·로그인 창.

(.scratch/ai-panel-conversations/04 + .scratch/product-benchmark/issues/12)
runner/spawner 주입으로 실 CLI 없이 검증 (ADR 0009 fake 격리 패턴).
"""
import json
import os

import pytest

from swing_trader.chat.auth import (
    AUTH_ERROR_CODE,
    ClaudeAuthService,
    classify_auth_failure,
    classify_auth_failure_text,
)

_ACCOUNT_JSON = json.dumps(
    {
        "loggedIn": True,
        "authMethod": "claude.ai",
        "apiProvider": "firstParty",
        "email": "me@example.com",
        "orgName": "me's Organization",
        "subscriptionType": "max",
    }
)


class FakeRun:
    """runner 주입 — 커맨드별 (exit_code, output) 스크립트 재생.

    2단 구조라 상태 조회(`auth status --json`)와 실호출 검증(`-p`)이 서로
    다른 커맨드다. 어느 쪽이 실제로 스폰됐는지 calls로 검증한다.
    """

    def __init__(
        self,
        *,
        status: tuple[int, str] = (0, _ACCOUNT_JSON),
        verify: tuple[int, str] = (0, "ok"),
    ):
        self.status_result = status
        self.verify_result = verify
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append(cmd)
        if "-p" in cmd:
            return self.verify_result
        return self.status_result

    @property
    def verify_calls(self) -> list[list[str]]:
        return [c for c in self.calls if "-p" in c]


@pytest.fixture(autouse=True)
def _clean_env():
    """테스트 간 env 오염 방지."""
    saved = os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    yield
    if saved is None:
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    else:
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = saved


# ── A. 싼 상태 조회 — `claude auth status --json` ────────────────────────────

def test_status_uses_auth_status_json_not_model_call(tmp_path):
    """기본 상태 조회는 토큰·시간을 쓰는 `claude -p`를 스폰하면 안 된다."""
    run = FakeRun()
    svc = ClaudeAuthService(tmp_path, runner=run)
    out = svc.status()
    assert run.calls == [["claude", "auth", "status", "--json"]]
    assert run.verify_calls == []
    assert out["logged_in"] is True
    assert out["connected"] is True          # 하위호환 필드 유지
    assert out["token_saved"] is False       # 하위호환 필드 유지
    assert isinstance(out["detail"], str)    # 하위호환 필드 유지
    assert out["verified"] is None           # 실호출로 확인되지 않음


def test_status_exposes_account_identity(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    account = svc.status()["account"]
    assert account["email"] == "me@example.com"
    assert account["subscription_type"] == "max"
    assert account["auth_method"] == "claude.ai"
    assert account["org_name"] == "me's Organization"


def test_status_logged_out(tmp_path):
    run = FakeRun(status=(0, json.dumps({"loggedIn": False})))
    out = ClaudeAuthService(tmp_path, runner=run).status()
    assert out["logged_in"] is False
    assert out["connected"] is False
    assert out["account"] is None
    assert "로그인" in out["detail"]


def test_status_tolerates_noise_around_json(tmp_path):
    """CLI가 경고 한 줄을 앞에 뱉어도 JSON 본문만 골라 읽는다."""
    noisy = "warning: something\n" + _ACCOUNT_JSON + "\n"
    out = ClaudeAuthService(tmp_path, runner=FakeRun(status=(0, noisy))).status()
    assert out["logged_in"] is True


def test_status_unparseable_output(tmp_path):
    out = ClaudeAuthService(tmp_path, runner=FakeRun(status=(0, "???"))).status()
    assert out["logged_in"] is False
    assert out["connected"] is False


def test_status_cli_missing(tmp_path):
    def boom(cmd, timeout):
        raise FileNotFoundError("claude 없음")

    out = ClaudeAuthService(tmp_path, runner=boom).status()
    assert out["connected"] is False
    assert out["logged_in"] is False
    assert "CLI" in out["detail"]


def test_status_timeout(tmp_path):
    import subprocess

    def slow(cmd, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    out = ClaudeAuthService(tmp_path, runner=slow).status()
    assert out["connected"] is False
    assert "초과" in out["detail"]


def test_status_reports_console_support(tmp_path):
    """콘솔 창 열기는 보조 수단 — 지원 여부를 UI가 알아야 버튼을 감춘다."""
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), console_supported=False)
    assert svc.status()["console_supported"] is False
    svc2 = ClaudeAuthService(tmp_path, runner=FakeRun(), console_supported=True)
    assert svc2.status()["console_supported"] is True


# ── A. 비싼 실호출 검증 — `claude -p` (별도 동작) ────────────────────────────

def test_verify_calls_model_and_reports_verified(tmp_path):
    run = FakeRun(verify=(0, "ok"))
    out = ClaudeAuthService(tmp_path, runner=run).verify()
    assert run.verify_calls, "verify는 실제 호출 경로를 써야 한다"
    assert out["verified"] is True
    assert out["connected"] is True
    assert out["account"]["email"] == "me@example.com"  # 계정 식별 동반


def test_verify_detects_expired_token_even_when_logged_in(tmp_path):
    """실측된 함정 — auth status는 loggedIn: true인데 실호출은 401."""
    run = FakeRun(
        status=(0, _ACCOUNT_JSON),
        verify=(1, 'API Error: 401 {"error":{"message":"OAuth token has expired"}}'),
    )
    out = ClaudeAuthService(tmp_path, runner=run).verify()
    assert out["logged_in"] is True
    assert out["verified"] is False
    assert out["connected"] is False
    assert "만료" in out["detail"] or "무효" in out["detail"]


def test_verify_not_logged_in(tmp_path):
    run = FakeRun(
        status=(0, json.dumps({"loggedIn": False})),
        verify=(1, "Not logged in · Please run /login"),
    )
    out = ClaudeAuthService(tmp_path, runner=run).verify()
    assert out["verified"] is False
    assert "로그인" in out["detail"]


def test_verify_cli_missing(tmp_path):
    def boom(cmd, timeout):
        raise FileNotFoundError("claude 없음")

    out = ClaudeAuthService(tmp_path, runner=boom).verify()
    assert out["verified"] is False
    assert "CLI" in out["detail"]


def test_verify_timeout(tmp_path):
    import subprocess

    def slow(cmd, timeout):
        if "-p" in cmd:
            raise subprocess.TimeoutExpired(cmd, timeout)
        return 0, _ACCOUNT_JSON

    out = ClaudeAuthService(tmp_path, runner=slow).verify()
    assert out["verified"] is False
    assert "초과" in out["detail"]


# ── C. 인증 실패 분류 — 프론트 문자열 파싱을 대체하는 단일 판정 ─────────────

def test_classify_auth_failure_matches_known_shapes():
    assert classify_auth_failure("API Error: 401 OAuth token has expired")
    assert classify_auth_failure("Failed to authenticate. Please run /login")
    assert classify_auth_failure("Not logged in")
    assert classify_auth_failure("Invalid bearer token")
    assert classify_auth_failure("authentication_error")


def test_classify_auth_failure_ignores_unrelated():
    assert not classify_auth_failure("응답 시간 초과(600초)")
    assert not classify_auth_failure("spec 검증 실패: 노드 타입 없음")
    assert not classify_auth_failure(None)
    assert not classify_auth_failure("")


def test_classify_auth_failure_text_matches_sdk_dump():
    """SDK가 어시스턴트 텍스트로 흘리는 401 원문 — 라이브 실측 문자열."""
    assert classify_auth_failure_text(
        "Failed to authenticate. API Error: 401 OAuth access token has expired. "
        "Re-authenticate to continue."
    )
    assert classify_auth_failure_text(
        'API Error: 401 {"type":"error","error":{"type":"authentication_error"}}'
    )
    assert classify_auth_failure_text("Invalid bearer token")


def test_classify_auth_failure_text_ignores_prose_about_auth():
    """인증을 **주제로** 다루는 정상 답변은 삼키지 않는다 (느슨한 마커 금지)."""
    assert not classify_auth_failure_text(
        "401 에러가 나면 설정 → Claude 연결에서 재연결하세요."
    )
    assert not classify_auth_failure_text("먼저 authenticate 해야 합니다.")
    assert not classify_auth_failure_text("Not logged in 상태를 확인하는 방법은…")
    assert not classify_auth_failure_text(None)
    assert not classify_auth_failure_text("")


def test_auth_error_code_is_stable():
    assert AUTH_ERROR_CODE == "auth_expired"


# ── 장기 토큰 저장/삭제 — env 즉시 반영, 값 미노출 ──────────────────────────

def test_save_token_persists_and_sets_env(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    svc.save_token("sk-ant-oat01-abc")
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-abc"
    assert svc.status()["token_saved"] is True
    # 새 인스턴스(재기동)가 파일에서 env 복원
    os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN")
    svc2 = ClaudeAuthService(tmp_path, runner=FakeRun())
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-abc"
    assert svc2.status()["token_saved"] is True


def test_status_never_leaks_token_value(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    svc.save_token("sk-ant-oat01-supersecret")
    assert "supersecret" not in json.dumps(svc.status(), ensure_ascii=False)
    assert "supersecret" not in json.dumps(svc.verify(), ensure_ascii=False)


def test_save_token_rejects_blank_or_whitespace(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    with pytest.raises(ValueError):
        svc.save_token("  ")
    with pytest.raises(ValueError):
        svc.save_token("has space")


def test_clear_token_removes_file_and_env(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    svc.save_token("sk-ant-oat01-abc")
    svc.clear_token()
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
    assert svc.status()["token_saved"] is False


# ── B. 로그인 창 — 보조 수단(있으면 좋은 것), mode 화이트리스트 ─────────────

def test_open_login_window_modes(tmp_path):
    spawned: list[str] = []
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), spawner=spawned.append)
    svc.open_login_window("login")
    svc.open_login_window("setup-token")
    assert len(spawned) == 2
    assert "claude" in spawned[0] and "setup-token" not in spawned[0]
    assert "claude setup-token" in spawned[1]


def test_open_login_window_rejects_unknown_mode(tmp_path):
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), spawner=lambda c: None)
    with pytest.raises(ValueError):
        svc.open_login_window("evil; rm -rf /")


def test_open_login_window_unsupported_platform_raises(tmp_path):
    """콘솔 미지원 플랫폼 — 웹 복구 흐름은 그대로 살아 있고 여기만 막힌다."""
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), console_supported=False)
    with pytest.raises(RuntimeError):
        svc.open_login_window("setup-token")
