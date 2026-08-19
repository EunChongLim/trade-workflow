"""ClaudeAuthService — 2단 상태 확인·장기 토큰·로그인 창.

(.scratch/ai-panel-conversations/04 + .scratch/product-benchmark/issues/12)
runner/spawner 주입으로 실 CLI 없이 검증 (ADR 0009 fake 격리 패턴).
"""
import json
import os

import pytest

from swing_trader.chat.auth import (
    AUTH_ERROR_CODE,
    AuthFailureMemo,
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


# ── C2. 텍스트 판정 오탐/미탐 회귀 고정 (감사 우려 1) ───────────────────────
#
# 감사 실측: 좁은 판정에도 오탐이 3/8 남아 있었다 — 인증 문구를 **인용한 정상
# 답변**이 통째로 폐기됐다. 아래 두 표가 양쪽을 함께 못 박는다.
#   - 정상 답변 8종(감사 후보군) → 전부 통과해야 한다
#   - 실측 401 원문 → 전부 잡혀야 한다 (너무 좁히면 사용자가 원문을 다시 본다)

_BENIGN_ANSWERS = (
    # 감사가 오탐으로 잡아낸 3건
    "이 노드는 authentication_error 라는 문구를 로그에 남깁니다.",
    "please run /login 이라는 안내가 나오면 로그인이 필요합니다.",
    "invalid bearer token 이라는 메시지를 본 적 있으신가요?",
    # 나머지 후보군 — 인증을 주제로 한 평범한 설명
    "401 에러가 나면 설정 → Claude 연결에서 재연결하세요.",
    "먼저 authenticate 해야 합니다.",
    "Not logged in 상태를 확인하는 방법은 설정 모달에 있습니다.",
    "API 호출이 실패하면 authentication 관련 설정을 먼저 보세요.",
    "oauth token has expired 문구가 보이면 장기 토큰을 새로 발급하세요.",
)

_SDK_401_DUMPS = (
    "Failed to authenticate. API Error: 401 OAuth access token has expired. "
    "Re-authenticate to continue.",
    'API Error: 401 {"type":"error","error":{"type":"authentication_error",'
    '"message":"OAuth token has expired"}}',
    "Invalid bearer token",
    "OAuth token has expired.",
    "Failed to authenticate. Please run /login",
)


@pytest.mark.parametrize("answer", _BENIGN_ANSWERS)
def test_classify_auth_failure_text_does_not_swallow_normal_answers(answer):
    """인증 문구를 **인용한** 정상 답변은 삼키지 않는다 (오탐 0)."""
    assert not classify_auth_failure_text(answer)


@pytest.mark.parametrize("dump", _SDK_401_DUMPS)
def test_classify_auth_failure_text_still_catches_real_401(dump):
    """진짜 401 원문은 여전히 잡는다 — 놓치면 사용자가 원문을 다시 본다 (미탐 0)."""
    assert classify_auth_failure_text(dump)


def test_classify_auth_failure_text_is_case_insensitive():
    assert classify_auth_failure_text(
        "FAILED TO AUTHENTICATE. API ERROR: 401 ..."
    )


# ── C3. 인증 실패의 기억 — 만료 토큰에서 입력 차단 (감사 우려 2) ────────────

def test_status_reports_auth_failed_after_a_recorded_failure(tmp_path):
    """`loggedIn: true`인데 401을 겪은 상태 — status가 그 사실을 실어 보낸다.

    이 머신의 실제 상태다: 자격 파일은 있고(`auth status` 통과) 액세스 토큰만
    만료. 기억이 없으면 프론트 게이트가 열려 401 왕복이 그대로 남는다.
    """
    memo = AuthFailureMemo()
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), memo=memo)
    assert svc.status()["auth_failed"] is False

    memo.record()
    out = svc.status()
    assert out["logged_in"] is True          # CLI는 여전히 로그인됐다고 한다
    assert out["auth_failed"] is True        # 그러나 실제 호출은 실패했다
    assert out["connected"] is False
    assert "인증 실패" in out["detail"]


def test_verify_success_clears_the_memo(tmp_path):
    """실제 호출이 되면 기억을 지운다 — 입력 차단이 풀리는 유일한 자동 경로."""
    memo = AuthFailureMemo()
    memo.record()
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(verify=(0, "ok")), memo=memo)
    out = svc.verify()
    assert out["verified"] is True
    assert out["auth_failed"] is False
    assert memo.seen is False


def test_verify_auth_failure_records_the_memo(tmp_path):
    memo = AuthFailureMemo()
    svc = ClaudeAuthService(
        tmp_path,
        runner=FakeRun(verify=(1, "Failed to authenticate. API Error: 401")),
        memo=memo,
    )
    out = svc.verify()
    assert out["auth_failed"] is True
    assert memo.seen is True


def test_verify_unrelated_failure_does_not_lock_input(tmp_path):
    """네트워크·CLI 이상으로 채팅이 잠기면 안 된다 (과잉 차단 금지)."""
    memo = AuthFailureMemo()
    svc = ClaudeAuthService(
        tmp_path, runner=FakeRun(verify=(1, "socket hang up")), memo=memo
    )
    out = svc.verify()
    assert out["verified"] is False
    assert out["auth_failed"] is False
    assert memo.seen is False


def test_saving_a_token_clears_the_memo(tmp_path):
    """새 자격이 들어오면 옛 실패로 계속 막지 않는다 — 죽었으면 다음 턴이 다시 기록."""
    memo = AuthFailureMemo()
    memo.record()
    svc = ClaudeAuthService(tmp_path, runner=FakeRun(), memo=memo)
    svc.save_token("sk-ant-oat01-abc")
    assert memo.seen is False
    assert svc.status()["auth_failed"] is False


def test_memo_defaults_to_the_process_global(tmp_path):
    """주입하지 않으면 프로세스 전역 1벌 — 자격이 전역 1벌이기 때문."""
    from swing_trader.chat.auth import AUTH_FAILURE_MEMO

    svc = ClaudeAuthService(tmp_path, runner=FakeRun())
    AUTH_FAILURE_MEMO.record()
    try:
        assert svc.status()["auth_failed"] is True
    finally:
        AUTH_FAILURE_MEMO.clear()
