"""배포 형태 — 바인드 주소·허용 오리진·워커 수 (이슈 17 B·C항).

이 앱은 **혼자 쓰던 로컬 도구**가 소수 사용자용으로 커진 형태다. 그래서 배포와
관련된 값들이 여기 한 곳에 모인다: 어디에 바인드하는가, 어떤 오리진을 믿는가,
쿠키를 평문으로 흘려도 되는가, 워커를 몇 개 띄우는가.

## 두 가지 원칙

1. **기본은 로컬**(`127.0.0.1`). 외부 노출은 언제나 **명시적 opt-in**이다.
   설정을 안 건드리면 지금까지와 똑같이 이 머신에서만 뜬다.
2. **HTTPS는 이 앱이 종단하지 않는다**(PRD 명시 비목표). 비루프백으로 뜨는
   순간 리버스 프록시(nginx/Caddy) 뒤에 두라고 **기동 로그가 경고**한다.

## 워커 수 — 왜 1개여야 하는가 (C항)

이 앱의 동시성 방어는 **전부 프로세스 안의 ``threading.Lock``**이다:
``UserStoreRegistry``(사용자당 스토어 1묶음), ``SettingsStore``, ``SessionStore``,
``PaperLedger``, ``RunHistory``. 워커가 둘이면 같은 파일을 두 프로세스가 각자의
락으로 열고, **원자적 쓰기 보장이 사라진다** — 마지막에 쓴 쪽이 남의 변경을
통째로 덮는다(read-modify-write 유실).

그래서 ``serve.py``는 워커 수를 **고정 1**로 띄우고 ``--workers``를 거부하며,
그걸 우회해 뜬 경우(``uvicorn --workers N`` 직접 실행, ``WEB_CONCURRENCY``)에는
기동 로그에 크게 경고한다. 성능을 이유로 워커를 늘리려면 락을 프로세스 밖으로
(파일 락/DB) 먼저 옮겨야 한다.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import sys

logger = logging.getLogger(__name__)

# 바인드 기본값 — **로컬 전용**. 이 값을 바꾸는 것이 곧 "외부에 연다"는 결정이다.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000

# 개발 모드(Vite dev 서버)의 오리진. CORS 기본 허용 1건 — 기존 동작 그대로다.
DEV_ORIGIN = "http://localhost:5173"

ENV_HOST = "SWING_TRADER_HOST"
ENV_PORT = "SWING_TRADER_PORT"
ENV_COOKIE_SECURE = "SWING_TRADER_COOKIE_SECURE"
ENV_ALLOWED_ORIGINS = "SWING_TRADER_ALLOWED_ORIGINS"
ENV_WORKERS = "WEB_CONCURRENCY"

# 이 앱이 지원하는 워커 수. 상수로 박아 두는 이유는 위 독스트링 참조.
SUPPORTED_WORKERS = 1


def cookie_secure_enabled(env: dict[str, str] | None = None) -> bool:
    """세션 쿠키에 ``Secure``를 붙일 것인가 (``SWING_TRADER_COOKIE_SECURE``).

    이슈 13이 만든 훅. https로 서비스할 때만 켠다 — http에서 켜면 브라우저가
    쿠키를 아예 보내지 않아 로그인이 되지 않는다. ``api/accounts.py``의 쿠키
    발급이 이 함수 하나를 본다(보안 플래그의 판정처가 둘이면 안 된다).
    """
    source = os.environ if env is None else env
    return source.get(ENV_COOKIE_SECURE, "").strip().lower() in ("1", "true", "yes")


def is_loopback(host: str) -> bool:
    """이 주소로 뜨면 "이 머신에서만" 접속 가능한가."""
    candidate = (host or "").strip().strip("[]")
    if candidate.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        # 호스트명(도메인)은 해석하지 않는다 — 루프백이라고 단정할 근거가 없다.
        return False


def _argv_value(argv: list[str], *flags: str) -> str | None:
    """``--host 1.2.3.4`` / ``--host=1.2.3.4`` 두 형태를 모두 읽는다."""
    for index, token in enumerate(argv):
        for flag in flags:
            if token == flag and index + 1 < len(argv):
                return argv[index + 1]
            if token.startswith(flag + "="):
                return token[len(flag) + 1:]
    return None


def bind_host(argv: list[str] | None = None, env: dict[str, str] | None = None) -> str:
    """실제로 바인드된 주소의 **최선의 추정**.

    경고를 찍는 것이 목적이라 "어떻게 떴든" 알아내야 한다. 그래서 우리 진입점
    (``serve.py``)이 세우는 env뿐 아니라 ``uvicorn --host 0.0.0.0`` 직접 실행의
    argv도 본다. 둘 다 없으면 기본값(로컬).
    """
    source = os.environ if env is None else env
    from_argv = _argv_value(list(argv if argv is not None else sys.argv), "--host")
    if from_argv:
        return from_argv
    return source.get(ENV_HOST, "").strip() or DEFAULT_HOST


def bind_port(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    source = os.environ if env is None else env
    raw = _argv_value(list(argv if argv is not None else sys.argv), "--port")
    if not raw:
        raw = source.get(ENV_PORT, "").strip()
    try:
        port = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def extra_origins(env: dict[str, str] | None = None) -> list[str]:
    """``SWING_TRADER_ALLOWED_ORIGINS`` — 쉼표 구분 추가 오리진.

    **이슈 13의 CSRF 판정과 같은 변수 하나를 본다**(스펙 B항 "중복·충돌 없이
    하나로"). 게이트의 ``is_allowed_origin``은 이 목록 + 루프백을 허용하고,
    CORS는 이 목록 + 개발 오리진을 허용한다 — 판정 규칙은 다르지만 사용자가
    관리하는 **입력은 한 개**다.
    """
    source = os.environ if env is None else env
    raw = source.get(ENV_ALLOWED_ORIGINS, "")
    return [o.strip() for o in raw.split(",") if o.strip()]


def cors_origins(env: dict[str, str] | None = None) -> list[str]:
    """CORS ``allow_origins``. 기본은 개발 오리진 1건 — 기존 하드코딩과 동일 동작."""
    origins = [DEV_ORIGIN]
    for origin in extra_origins(env):
        if origin not in origins:
            origins.append(origin)
    return origins


def worker_count(
    argv: list[str] | None = None, env: dict[str, str] | None = None
) -> int:
    """이 프로세스 묶음이 몇 개의 워커로 떠 있는가 (추정).

    ``uvicorn --workers N`` / ``gunicorn -w N`` / ``WEB_CONCURRENCY`` 세 경로를
    본다. 멀티 워커에서는 마스터가 같은 argv로 워커를 fork 하므로, 워커
    프로세스 안에서도 이 판정이 성립한다.
    """
    source = os.environ if env is None else env
    tokens = list(argv if argv is not None else sys.argv)
    raw = _argv_value(tokens, "--workers", "-w") or source.get(ENV_WORKERS, "")
    try:
        count = int(str(raw).strip())
    except (TypeError, ValueError):
        return SUPPORTED_WORKERS
    return count if count >= 1 else SUPPORTED_WORKERS


# ── 기동 경고 ───────────────────────────────────────────────────────────────
# 문자열을 반환하는 순수 함수 + 그것을 찍는 얇은 함수로 나눈다. 테스트가
# 로그 캡처 없이 내용을 검사할 수 있고, 호출처(lifespan·serve)가 둘 다 쓴다.

# ⚠️ 이 문구들은 **Windows 콘솔로 나간다**. 한국어 Windows의 기본 코드 페이지는
# cp949이고, 거기엔 em dash(—)나 ⚠ 같은 글자가 없어서 그대로 쓰면 기동이
# UnicodeEncodeError로 죽는다(실측). 콘솔에 닿는 문자열은 cp949로 인코딩 가능한
# 범위만 쓴다 — tests/test_deployment.py가 이걸 못 박는다.
NON_LOOPBACK_WARNING = (
    "외부 노출 바인드({host}) - 이 앱은 HTTPS를 자체 종단하지 않습니다. "
    "nginx/Caddy 같은 리버스 프록시 뒤에 두고 프록시에서 TLS를 끝내세요."
)
PLAINTEXT_COOKIE_WARNING = (
    "세션 쿠키가 평문으로 흐릅니다 - https로 서비스한다면 "
    f"{ENV_COOKIE_SECURE}=1 을 켜세요(http에서 켜면 로그인이 되지 않습니다)."
)
MULTI_WORKER_WARNING = (
    "워커가 {workers}개로 떠 있습니다 - 이 앱은 단일 워커 전용입니다. "
    "동시성 방어가 전부 프로세스 안의 threading.Lock이라 워커가 갈리면 "
    "설정/세션/워크스페이스/원장의 원자적 쓰기가 깨집니다(마지막 쓴 쪽이 덮어씀). "
    "워커 수를 1로 되돌리세요."
)

# 콘솔로 나가는 문구 전량 — 인코딩 회귀 테스트가 이 목록을 훑는다.
CONSOLE_MESSAGES = (
    NON_LOOPBACK_WARNING,
    PLAINTEXT_COOKIE_WARNING,
    MULTI_WORKER_WARNING,
)


def startup_warnings(*, host: str, workers: int, cookie_secure: bool) -> list[str]:
    """기동 시 찍어야 할 경고 문구들. 아무 문제 없으면 빈 목록."""
    warnings: list[str] = []
    if not is_loopback(host):
        warnings.append(NON_LOOPBACK_WARNING.format(host=host))
        if not cookie_secure:
            warnings.append(PLAINTEXT_COOKIE_WARNING)
    if workers > SUPPORTED_WORKERS:
        warnings.append(MULTI_WORKER_WARNING.format(workers=workers))
    return warnings


def log_startup_warnings(log: logging.Logger | None = None) -> list[str]:
    """현재 프로세스 상태(argv/env)를 보고 경고를 찍는다. 찍은 문구를 반환."""
    messages = startup_warnings(
        host=bind_host(),
        workers=worker_count(),
        cookie_secure=cookie_secure_enabled(),
    )
    target = log or logger
    for message in messages:
        target.warning("[배포 경고] %s", message)
    return messages
