"""ClaudeAuthService — 앱 내 Claude 연결 (.scratch/ai-panel-conversations/04 + 이슈 12).

완전 원버튼 웹 OAuth는 불가(CLI 로그인 흐름이 TTY 전용·외부 앱 OAuth 미제공) —
로컬 1인 도구라는 전제로 다음을 제공한다:

- **2단 상태 확인** (이슈 12 A):
  1. `claude auth status --json` — 즉시·무료. 로그인 여부와 계정 식별
     (email/orgName/subscriptionType)을 준다. 기본 상태 조회는 이 경로만 쓴다.
  2. `claude -p` 1회 실행 — 액세스 토큰이 실제로 살아 있는지 확인하는 **별도 동작**.
     `auth status`는 토큰이 만료돼도 `loggedIn: true`를 준다(실측)라서 필요하지만,
     비싸므로(토큰·수십 초) 사용자가 명시로 누를 때만 돈다.
  서버 루프에서 asyncio 서브프로세스는 금지(이슈 03 — --reload Selector 루프)라
  sync `subprocess.run`(threadpool 엔드포인트) 사용.

- **장기 토큰**: `claude setup-token` 발급 토큰을 저장하고
  `CLAUDE_CODE_OAUTH_TOKEN` env로 주입 — CLI가 이 env를 쓰는 것 실측 확인.
  credentials.json 만료(~수 주)와 무관해져 401 재발을 막는다.
  저장은 `.cache/chat/oauth_token.json` 로컬 플레인텍스트(KIS .env와 동일 신뢰 모델),
  값은 API로 반환하지 않는다(boolean만).

- **로그인 창**: 데스크톱에 콘솔 창을 띄운다 — **보조 수단**일 뿐이다(아래 참조).

## 왜 `setup-token`을 서버에서 스트리밍하지 않는가 (이슈 12 B — 탐침 결과)

파이프(비-TTY)로 `claude setup-token`을 스폰해 실측한 결과:

    ERROR  Raw mode is not supported on the current process.stdin,
           which Ink uses as input stream by default.

즉 **stdout에 URL을 뱉지 않고 즉시 실패**하며, 프로세스는 살아남아 매달린다.
URL을 프론트로 흘려보내는 방식은 성립하지 않는다. 유일한 우회는 PTY를 붙이는
것인데 신규 의존성 금지(제약)라 채택하지 않았다.

→ 그래서 **웹 UI는 "복사 가능한 명령어 + 단계 안내"로 마감**한다. 사용자는 자기
터미널에서 `claude setup-token`을 실행하고 발급된 `sk-ant-oat…`를 웹 입력란에
붙여넣으면 브라우저 안에서 복구가 완결된다. 콘솔 창 자동 열기는 그 위에 얹는
**편의**일 뿐이라, 플랫폼이 지원하지 않으면 `console_supported: false`로 알리고
UI가 버튼을 감춘다 — 없어도 복구는 된다.

runner/spawner는 주입 가능 — 테스트는 fake (ADR 0009 격리 패턴).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

_TOKEN_FILE = "oauth_token.json"
_ENV_KEY = "CLAUDE_CODE_OAUTH_TOKEN"

# 1단 — 즉시·무료. 계정 식별 + loggedIn.
_STATUS_CMD = ["claude", "auth", "status", "--json"]
_STATUS_TIMEOUT_SEC = 20.0
# 2단 — 실제 호출 가능 여부. 저렴한 모델로 1단어. 사용자가 명시로 누를 때만.
_VERIFY_CMD = ["claude", "-p", "ok", "--model", "claude-haiku-4-5-20251001"]
_VERIFY_TIMEOUT_SEC = 60.0

# 채팅 에러 이벤트에 실리는 분류 코드 — 프론트가 문자열을 파싱하지 않게 한다.
AUTH_ERROR_CODE = "auth_expired"


class AuthFailureMemo:
    """`마지막 Claude 호출이 인증 실패로 끝났다`는 1비트 기억.

    ## 왜 필요한가 (감사 우려 2)

    입력 차단 게이트는 ``auth status``의 ``logged_in``만 봤다. 그런데 이 머신의
    실제 상태는 ``loggedIn: true`` + ``claude -p`` 401 — **자격 파일은 있는데
    액세스 토큰만 만료**다. 그래서 게이트가 열려 있고, 사용자는 메시지를 보내
    401을 받고 나서야 복구 카드를 본다. 이슈 12 D항이 없애려던 그 왕복이다.

    ``verify``(=``claude -p``)를 자동으로 돌리면 판정은 정확해지지만 비싸다 —
    이슈 12가 이미 명시적 버튼으로 분리한 동작이다. 반면 **이미 겪은 실패를
    기억하는 것은 공짜**다. 그래서 실패를 한 번 만나면 그 사실을 남기고,
    다음 진입부터는 먼저 막고 안내한다.

    ## 왜 프론트가 아니라 백엔드인가

    - 새로고침·새 탭·캔버스 전환에서 기억이 사라지면 401 왕복이 그대로 돌아온다.
      프론트 state는 새로고침 한 번에 증발한다.
    - 만료된 자격은 **프로세스 전역 1벌**이다(소유자 구독 공유, ADR 0010 ①).
      한 사용자의 턴이 겪은 401은 다음 사용자에게도 성립하는 사실이라, 사용자별
      스토어가 아니라 자격과 같은 수명(프로세스)에 두는 것이 맞다.
    - 프론트는 이미 패널 진입 시 ``/chat/claude-auth/status``를 부른다 —
      플래그를 그 응답에 실어 보내면 **추가 왕복도 CLI 스폰도 없다**.

    ## 과잉 차단 방지

    기록은 ``AUTH_ERROR_CODE``가 붙는 자리(=인증으로 분류된 실패)에서만 한다.
    타임아웃·스펙 검증 실패 같은 무관한 오류는 여기 닿지 않는다. 해제는
    ``verify`` 성공·토큰 저장 — 즉 "다시 된다"가 확인된 순간이다.
    프로세스 재기동으로도 초기화된다(디스크에 남기지 않는 이유).
    """

    def __init__(self) -> None:
        self._seen = False

    @property
    def seen(self) -> bool:
        return self._seen

    def record(self) -> None:
        self._seen = True

    def clear(self) -> None:
        self._seen = False


# 프로세스 전역 기본 인스턴스 — 자격이 전역 1벌이라 기억도 전역 1벌.
# 주입 가능(테스트·격리): ClaudeAuthService·ChatSessionManager 생성자 인자.
AUTH_FAILURE_MEMO = AuthFailureMemo()

# 인증 실패로 판정할 마커(소문자 비교). CLI/SDK가 뱉는 실측 문구 모음.
# **에러 메시지 전용** — 기계가 만든 짧은 문자열이라 느슨해도 안전하다.
_AUTH_MARKERS = (
    "401",
    "not logged in",
    "authenticate",
    "authentication_error",
    "invalid bearer token",
    "oauth token has expired",
    "please run /login",
)

# **어시스턴트 텍스트 전용** 신호 — SDK가 401 본문을 그대로 텍스트로 흘릴 때만
# 잡는다(실측: `Failed to authenticate. API Error: 401 {...}`).
#
# 왜 따로 두는가: 위 느슨한 마커를 사람이 읽는 답변 본문에 적용하면 사용자가
# 인증을 **주제로** 물었을 때의 정상 답변("401이 뜨면 …", "authenticate 하려면 …")
# 까지 인증 실패로 오인해 삼켜 버린다. 텍스트 경로는 좁게 판정한다.
#
# 마커 하나로 판정하던 이전 판정은 오탐이 남아 있었다(감사 실측 3/8 —
# "please run /login 이라는 안내가 나오면…" 같은 **정상 답변**을 삼킴).
# 그래서 단일 키워드 매칭을 버리고 **구조**를 본다 (아래 classify 참조).
_SDK_AUTH_TEXT_SIGNALS = (
    re.compile(r"failed to authenticate"),
    re.compile(r"api error:\s*401"),
    re.compile(r"invalid bearer token"),
    re.compile(r"authentication_error"),
    re.compile(r"oauth (?:access )?token has expired"),
    re.compile(r"please run /login"),
)
# 마커 1개짜리 텍스트를 "기계 덤프"로 인정하는 잔여 길이 한계 — 원문은 에러
# 문자열 **그 자체**이고(잔여 = 마침표·따옴표 정도), 사람의 답변은 그 문구를
# 문장 속에 **인용**한다(잔여 = 나머지 문장). 그 차이를 자릿수로 가른다.
_SIGNAL_RESIDUE_MAX = 4

# mode → 콘솔 창 명령 (화이트리스트 고정 문자열 — shell 주입면 없음)
_LOGIN_WINDOW_CMDS = {
    "login": 'start "Claude 로그인 — /login 을 입력하세요" cmd /k claude',
    "setup-token": 'start "Claude 장기 토큰 발급" cmd /k claude setup-token',
}


def classify_auth_failure(text: str | None) -> bool:
    """이 **에러 메시지**가 Claude 인증 실패를 뜻하는가 — 세션/서비스 공용 판정."""
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _AUTH_MARKERS)


def classify_auth_failure_text(text: str | None) -> bool:
    """이 **어시스턴트 답변 본문**이 SDK가 흘린 401 원문인가 (좁은 판정).

    True면 그 텍스트는 사람에게 보여줄 답변이 아니라 기계가 뱉은 인증 실패
    본문이다 — 노출·영속하지 않고 구조화된 안내로 대체한다.

    판정은 **구조**로 한다 (단일 키워드 매칭 금지):

    1. 신호가 둘 이상 동시에 등장하면 원문이다. 실측 덤프는 언제나 그렇다 —
       ``Failed to authenticate. API Error: 401 {"type":"authentication_error"…}``.
       사람이 답변에서 두 문구를 나란히 인용하는 일은 사실상 없다.
    2. 신호가 하나뿐이면, **그 신호가 곧 텍스트 전부일 때만** 원문이다
       (``Invalid bearer token``). 문장 속 인용
       (``invalid bearer token 이라는 메시지를 본 적 있으신가요?``)은 통과시킨다.
    """
    if not text:
        return False
    lowered = text.lower()
    hits = [m for p in _SDK_AUTH_TEXT_SIGNALS if (m := p.search(lowered))]
    if len(hits) >= 2:
        return True
    if len(hits) != 1:
        return False
    # 잔여 = 신호를 도려낸 나머지 (공백·구두점 제외). 기계 덤프면 거의 0이다.
    residue = lowered[: hits[0].start()] + lowered[hits[0].end() :]
    return len(re.sub(r"[\s.,:;!?()\[\]{}'\"`·—-]", "", residue)) <= _SIGNAL_RESIDUE_MAX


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
    """데스크톱 콘솔 창 기동 — Windows 전용 (start 는 cmd 내장).

    호출 전에 console_supported로 걸러진다 — 여기 도달하면 지원 플랫폼이다.
    """
    subprocess.Popen(command, shell=True)  # noqa: S602 — 화이트리스트 고정 문자열만 도달


def _extract_json(output: str) -> dict | None:
    """CLI 출력에서 JSON 오브젝트 본문만 골라 파싱 — 앞뒤 잡음 허용."""
    start = output.find("{")
    end = output.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(output[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class ClaudeAuthService:
    def __init__(
        self,
        state_dir: Path,
        *,
        runner: Callable[[list[str], float], tuple[int, str]] | None = None,
        spawner: Callable[[str], None] | None = None,
        console_supported: bool | None = None,
        memo: AuthFailureMemo | None = None,
    ) -> None:
        self._state_dir = Path(state_dir)
        self._runner = runner or _default_runner
        self._spawner = spawner or _default_spawner
        # 겪은 인증 실패의 기억 — 채팅 세션이 기록하고 여기서 읽어 프론트에 싣는다.
        self._memo = memo or AUTH_FAILURE_MEMO
        # 콘솔 창 자동 열기는 Windows에서만 검증됐다. 다른 플랫폼용 터미널 명령을
        # 추측으로 넣지 않고 "미지원"으로 알린다 — 웹 복구 흐름은 어차피 완결된다.
        self._console_supported = (
            sys.platform == "win32" if console_supported is None else console_supported
        )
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

    # ── 상태 확인 1단 — 즉시·무료 ────────────────────────────────────────────

    def _base(self, **fields) -> dict:
        """모든 응답의 공통 골격 — 기존 필드(connected/detail/token_saved) 보존."""
        return {
            "connected": False,
            "detail": "",
            "token_saved": self.token_saved(),
            "logged_in": False,
            "verified": None,  # None=실호출 미검증, True/False=검증 결과
            "account": None,
            "console_supported": self._console_supported,
            # 이번 프로세스에서 실제 인증 실패를 겪었는가 (AuthFailureMemo).
            # 프론트 입력 차단 게이트가 logged_in과 함께 본다 — 만료 토큰
            # (logged_in:true + 401)에서도 401 왕복 없이 먼저 막기 위해.
            "auth_failed": self._memo.seen,
        } | fields

    def status(self) -> dict:
        """`claude auth status --json` — 즉시 응답. 토큰 값 미노출(boolean만)."""
        try:
            _code, output = self._runner(_STATUS_CMD, _STATUS_TIMEOUT_SEC)
        except FileNotFoundError:
            return self._base(detail="claude CLI를 찾을 수 없다 — Claude Code 설치 필요")
        except subprocess.TimeoutExpired:
            return self._base(detail="상태 확인 시간 초과 — CLI 상태를 확인하세요")

        data = _extract_json(output)
        if data is None:
            return self._base(
                detail=output.strip()[:200] or "상태 확인 실패 — CLI 응답을 읽을 수 없다"
            )
        if not data.get("loggedIn"):
            return self._base(detail="로그인 필요 — 아래 안내로 재연결하세요")

        account = {
            "email": data.get("email"),
            "org_name": data.get("orgName"),
            "subscription_type": data.get("subscriptionType"),
            "auth_method": data.get("authMethod"),
        }
        if self._memo.seen:
            # 자격은 등록돼 있는데 실제 호출이 401로 끝난 적이 있다 = 만료.
            # status만으로는 영영 알 수 없는 사실이라 기억이 유일한 근거다.
            return self._base(
                logged_in=True,
                account=account,
                detail=(
                    "직전 호출이 인증 실패로 끝났습니다 — 재로그인하거나 장기 토큰을 "
                    "저장한 뒤 [호출 테스트]로 확인하세요"
                ),
            )
        return self._base(
            connected=True,
            logged_in=True,
            account=account,
            # loggedIn은 "자격이 등록됨"까지만 보증한다 — 액세스 토큰 만료는 못 잡는다.
            detail="로그인됨 — 실제 호출 가능 여부는 [호출 테스트]로 확인",
        )

    # ── 상태 확인 2단 — 비싼 실호출 (별도 동작) ─────────────────────────────

    def verify(self) -> dict:
        """`claude -p` 1회 — 액세스 토큰이 실제로 살아 있는지 확인한다.

        1단(status)의 계정 정보를 그대로 얹어 UI가 "누구로 연결됐는지"를 잃지 않게 한다.
        """
        base = self.status()
        try:
            code, output = self._runner(_VERIFY_CMD, _VERIFY_TIMEOUT_SEC)
        except FileNotFoundError:
            return base | {
                "connected": False,
                "verified": False,
                "detail": "claude CLI를 찾을 수 없다 — Claude Code 설치 필요",
            }
        except subprocess.TimeoutExpired:
            return base | {
                "connected": False,
                "verified": False,
                "detail": "호출 테스트 시간 초과 — 네트워크/CLI 상태를 확인하세요",
            }

        if code == 0:
            # 실제로 된다 = 기억 해제. 입력 차단 게이트가 여기서 풀린다.
            self._memo.clear()
            return base | {
                "connected": True,
                "verified": True,
                "detail": "연결됨 — 실제 호출 확인 ✓",
                "auth_failed": False,
            }
        auth_failed = base["auth_failed"]
        if "not logged in" in output.lower():
            detail = "로그인 필요 — 아래 안내로 재연결하세요"
            self._memo.record()
            auth_failed = True
        elif classify_auth_failure(output):
            detail = "자격 증명 만료·무효 — 재로그인 또는 장기 토큰 저장 필요"
            self._memo.record()
            auth_failed = True
        else:
            # 인증과 무관한 실패(네트워크·CLI 이상)로 입력을 잠그지 않는다.
            detail = output.strip()[:200] or f"호출 테스트 실패 (exit {code})"
        return base | {
            "connected": False,
            "verified": False,
            "detail": detail,
            "auth_failed": auth_failed,
        }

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
        # 새 자격이 들어왔다 — 옛 실패의 기억으로 채팅을 계속 잠그지 않는다.
        # (이 토큰도 죽었다면 다음 턴이 다시 기록한다)
        self._memo.clear()

    def clear_token(self) -> None:
        try:
            self._token_path().unlink(missing_ok=True)
        except OSError:
            pass
        os.environ.pop(_ENV_KEY, None)

    # ── 로그인 창 (보조 수단) ────────────────────────────────────────────────

    def open_login_window(self, mode: str) -> None:
        """데스크톱 콘솔 창 열기 — 없어도 웹 안내로 복구가 완결되는 **편의 기능**."""
        cmd = _LOGIN_WINDOW_CMDS.get(mode)
        if cmd is None:
            raise ValueError(f"mode는 {sorted(_LOGIN_WINDOW_CMDS)} 중 하나여야 한다")
        if not self._console_supported:
            raise RuntimeError(
                "이 환경에서는 콘솔 창 열기를 지원하지 않는다 — "
                "터미널에서 `claude setup-token`을 직접 실행하고 토큰을 붙여넣으세요"
            )
        self._spawner(cmd)
