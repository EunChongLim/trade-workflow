"""ClaudeAuthService — 앱 내 Claude 연결 (.scratch/ai-panel-conversations/04).

완전 원버튼 웹 OAuth는 불가(CLI 로그인 흐름이 TTY 전용·외부 앱 OAuth 미제공) —
로컬 1인 도구라는 전제로 세 가지를 제공한다:

- **상태 확인**: `claude -p` 1회 실행으로 연결/로그인 필요/자격 만료 구분.
  서버 루프에서 asyncio 서브프로세스는 금지(이슈 03 — --reload Selector 루프)라
  sync `subprocess.run`(threadpool 엔드포인트) 사용.
- **장기 토큰**: `claude setup-token` 발급 토큰을 저장하고
  `CLAUDE_CODE_OAUTH_TOKEN` env로 주입 — CLI가 이 env를 쓰는 것 실측 확인.
  credentials.json 만료(~수 주)와 무관해져 401 재발을 막는다.
  저장은 `.cache/chat/oauth_token.json` 로컬 플레인텍스트(KIS .env와 동일 신뢰 모델),
  값은 API로 반환하지 않는다(boolean만).
- **로그인 창**: 데스크톱에 콘솔 창(`claude` REPL 또는 `claude setup-token`)을
  띄운다 — 백엔드와 사용자가 같은 머신이라 성립하는 UX.

runner/spawner는 주입 가능 — 테스트는 fake (ADR 0009 격리 패턴).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

_TOKEN_FILE = "oauth_token.json"
_ENV_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
_CHECK_TIMEOUT_SEC = 60.0
# 상태 확인용 최소 호출 — 저렴한 모델로 1단어
_CHECK_CMD = ["claude", "-p", "ok", "--model", "claude-haiku-4-5-20251001"]

# mode → 콘솔 창 명령 (화이트리스트 고정 문자열 — shell 주입면 없음)
_LOGIN_WINDOW_CMDS = {
    "login": 'start "Claude 로그인 — /login 을 입력하세요" cmd /k claude',
    "setup-token": 'start "Claude 장기 토큰 발급" cmd /k claude setup-token',
}


def _default_runner(cmd: list[str], timeout: float) -> tuple[int, str]:
    """CLI 1회 실행 — (exit_code, stdout+stderr). sync — threadpool에서 호출."""
    proc = subprocess.run(  # noqa: S603 — 고정 인자 리스트, shell 미사용
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _default_spawner(command: str) -> None:
    """데스크톱 콘솔 창 기동 — Windows 전용 (start 는 cmd 내장)."""
    if sys.platform != "win32":  # pragma: no cover — win32 개발 환경
        raise RuntimeError("로그인 창 열기는 Windows에서만 지원한다")
    subprocess.Popen(command, shell=True)  # noqa: S602 — 화이트리스트 고정 문자열만 도달


class ClaudeAuthService:
    def __init__(
        self,
        state_dir: Path,
        *,
        runner: Callable[[list[str], float], tuple[int, str]] | None = None,
        spawner: Callable[[str], None] | None = None,
    ) -> None:
        self._state_dir = Path(state_dir)
        self._runner = runner or _default_runner
        self._spawner = spawner or _default_spawner
        # 기동 시 저장 토큰 → env 복원 (SDK·ClaudeIssueJudge 공용)
        token = self._load_token()
        if token:
            os.environ[_ENV_KEY] = token

    def _token_path(self) -> Path:
        return self._state_dir / _TOKEN_FILE

    def _load_token(self) -> str | None:
        try:
            data = json.loads(self._token_path().read_text(encoding="utf-8"))
            token = data.get("token")
            return token if isinstance(token, str) and token else None
        except (FileNotFoundError, ValueError, OSError):
            return None

    def token_saved(self) -> bool:
        return self._load_token() is not None

    # ── 상태 확인 ────────────────────────────────────────────────────────────

    def status(self) -> dict:
        """CLI 1회 실행으로 연결 상태 판정 — 값 노출 없음(token_saved boolean만)."""
        try:
            code, output = self._runner(_CHECK_CMD, _CHECK_TIMEOUT_SEC)
        except FileNotFoundError:
            return {
                "connected": False,
                "detail": "claude CLI를 찾을 수 없다 — Claude Code 설치 필요",
                "token_saved": self.token_saved(),
            }
        except subprocess.TimeoutExpired:
            return {
                "connected": False,
                "detail": "상태 확인 시간 초과 — 네트워크/CLI 상태를 확인하세요",
                "token_saved": self.token_saved(),
            }
        if code == 0:
            return {"connected": True, "detail": "연결됨", "token_saved": self.token_saved()}
        if "Not logged in" in output:
            detail = "로그인 필요 — [로그인 창 열기] 후 /login"
        elif "401" in output or "authenticate" in output.lower():
            detail = "자격 증명 만료·무효 — 재로그인 또는 장기 토큰 저장 필요"
        else:
            detail = output.strip()[:200] or f"확인 실패 (exit {code})"
        return {"connected": False, "detail": detail, "token_saved": self.token_saved()}

    # ── 장기 토큰 ────────────────────────────────────────────────────────────

    def save_token(self, token: str) -> None:
        token = token.strip()
        if not token or any(c.isspace() for c in token):
            raise ValueError("토큰 형식이 올바르지 않다 — 공백 없는 한 줄이어야 한다")
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._token_path().write_text(
            json.dumps({"token": token}), encoding="utf-8"
        )
        os.environ[_ENV_KEY] = token

    def clear_token(self) -> None:
        try:
            self._token_path().unlink(missing_ok=True)
        except OSError:
            pass
        os.environ.pop(_ENV_KEY, None)

    # ── 로그인 창 ────────────────────────────────────────────────────────────

    def open_login_window(self, mode: str) -> None:
        cmd = _LOGIN_WINDOW_CMDS.get(mode)
        if cmd is None:
            raise ValueError(f"mode는 {sorted(_LOGIN_WINDOW_CMDS)} 중 하나여야 한다")
        self._spawner(cmd)
