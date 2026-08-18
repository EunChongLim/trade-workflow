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

## 무인 스케줄러는 옵트인이다 (루프 3 차단 이슈 A)

자동매매 잡은 **실 KIS 모의계좌 클라이언트**를 물고 즉시 실행되는 기동 catch-up을
가진다. 그래서 "앱을 import 하면 뜨는" 형태여선 안 된다 — `pytest` 한 번이 실제
주문을 낼 수 있다. 여기서는 ``SWING_TRADER_SCHEDULER`` 하나로 결정하고, 프로덕션
진입점(``serve.py``)이 그 플래그를 세운다.

## 저장소 뿌리(`.cache/`)도 여기서 해석한다

경로 규약은 종전대로 cwd 상대 ``.cache/``지만, ``SWING_TRADER_CACHE_DIR``로 **주입
가능**하다. 테스트가 실 데이터에 닿지 않게 하는 유일한 잠금장치다.

## 로깅 (루프 3 차단 이슈 C)

무인 운영에서 로그는 사후 재구성의 유일한 근거다. ``configure_logging``이 회전
파일 싱크(INFO)와 조용한 콘솔(WARNING)을 단다.
"""

from __future__ import annotations

import ipaddress
import logging
import logging.handlers
import os
import sys
from pathlib import Path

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
ENV_SCHEDULER = "SWING_TRADER_SCHEDULER"
ENV_CACHE_DIR = "SWING_TRADER_CACHE_DIR"
ENV_LOG_LEVEL = "SWING_TRADER_LOG_LEVEL"

# 저장소 뿌리 기본값 — cwd 상대(종전 규약 그대로).
DEFAULT_CACHE_DIR = ".cache"

# 참으로 읽는 플래그 값들 — 다른 불리언 env(쿠키 Secure)와 같은 어휘.
TRUTHY = ("1", "true", "yes", "on")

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


def under_test(env: dict[str, str] | None = None) -> bool:
    """이 프로세스가 pytest 안에서 돌고 있는가.

    ``PYTEST_CURRENT_TEST``는 pytest가 매 테스트의 setup/call/teardown 동안
    세워 두는 표준 변수다. 여기 쓰는 곳은 **부작용 큰 배선의 2중 안전장치** 뿐이다
    (스케줄러 기동·파일 로그 싱크). 프로덕션 코드 경로를 테스트에서 갈아 끼우는
    용도가 아니다 — 그건 "테스트에선 통과, 운영에선 다름"을 만든다.
    """
    source = os.environ if env is None else env
    return bool(source.get("PYTEST_CURRENT_TEST"))


def scheduler_enabled(env: dict[str, str] | None = None) -> bool:
    """무인 자동매매 스케줄러를 띄울 것인가 (``SWING_TRADER_SCHEDULER``).

    **기본은 꺼짐**이다. 이 잡들은 실 KIS 모의계좌 클라이언트를 물고 기동 즉시
    한 번 도는 catch-up을 가지므로, "앱을 띄우면 딸려 온다"는 형태가 곧 사고다
    (`pytest`가 실주문을 낸다). 켜는 것은 명시 결정이고, 프로덕션 진입점
    ``serve.py``가 그 결정을 대신 세워 준다.

    pytest 안에서는 플래그가 켜져 있어도 거부한다 — 셸에 플래그를 켜 둔 채
    테스트를 돌리는 것이 가장 그럴듯한 사고 경로라, 거기서 한 번 더 끊는다.
    """
    source = os.environ if env is None else env
    if under_test(source):
        return False
    return source.get(ENV_SCHEDULER, "").strip().lower() in TRUTHY


def resolve_cache_dir(env: dict[str, str] | None = None) -> Path:
    """저장소 뿌리(``.cache/``) — 기본은 cwd 상대, ``SWING_TRADER_CACHE_DIR``로 주입."""
    source = os.environ if env is None else env
    raw = source.get(ENV_CACHE_DIR, "").strip()
    return Path(raw) if raw else Path(DEFAULT_CACHE_DIR)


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


# ── 로깅 싱크 ───────────────────────────────────────────────────────────────
# 무인으로 도는 잡(EOD 발굴·개장 발주)이 남기는 로그가 **사후 재구성의 유일한
# 근거**다. 그런데 이 저장소에는 로깅 설정이 한 줄도 없었고(basicConfig/dictConfig/
# FileHandler 0건), uvicorn 기본 설정은 ``uvicorn*`` 로거만 구성한다 — 루트는
# 핸들러 0개·레벨 WARNING이라 INFO는 전량 폐기되고 warning/exception만 lastResort로
# stderr에 나간 뒤 **재기동하면 사라졌다**.
#
# 결정:
#  - 파일 싱크 = ``<cache_dir>/logs/swing-trader.log`` (utf-8, 회전).
#    저장소 규약이 전부 ``.cache/`` 아래라 로그도 같은 뿌리에 둔다 — 백업·삭제·
#    격리(테스트는 tmp 뿌리)가 한 번에 따라온다.
#  - 파일 레벨 INFO(기본) — "그날 무슨 일이 있었나"는 INFO에 있다.
#  - 콘솔 레벨 WARNING — 개발 중 콘솔을 시끄럽게 만들지 않는다.
#  - 회전 2MB × 6개(현재+백업 5) ≈ 최대 12MB. 1인용 도구가 디스크를 먹지 않는
#    선에서 몇 주치가 남는 크기.
LOG_DIR_NAME = "logs"
LOG_FILE_NAME = "swing-trader.log"
LOG_MAX_BYTES = 2_000_000
LOG_BACKUP_COUNT = 5
FILE_LOG_LEVEL = logging.INFO
CONSOLE_LOG_LEVEL = logging.WARNING
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

# 우리 핸들러를 다시 알아보기 위한 표식 — 재호출(리로드·테스트)에서 중복 부착을
# 막는다. 모듈 전역 플래그 대신 핸들러에 이름을 붙이는 쪽을 택했다: 루트 로거를
# 되돌리면 상태도 함께 되돌아간다(숨은 전역 없음).
FILE_HANDLER_NAME = "swing-trader-file"
CONSOLE_HANDLER_NAME = "swing-trader-console"

# 요청마다 URL을 찍는 라이브러리들 — 파일이 그 소음으로 채워지면 사후 재구성이
# 오히려 어려워진다. 겸사겸사 **비밀 위생**이기도 하다: 쿼리스트링이 통째로 로그에
# 남는 경로를 애초에 만들지 않는다.
NOISY_LOGGERS = ("httpx", "httpcore", "urllib3")


class ConsoleHandler(logging.StreamHandler):
    """콘솔 코드 페이지가 못 담는 글자가 섞여도 **메시지를 잃지 않는** 핸들러.

    한국어 Windows의 기본 코드 페이지는 cp949이고 거기엔 em dash(—)가 없다. 이
    저장소는 그 한 글자로 기동이 죽은 사고를 두 번 겪었다(run.ps1·프로덕션 기동).
    로그도 같은 함정에 걸린다 — 기본 ``StreamHandler``는 터지진 않지만 예외를
    삼키고 "--- Logging error ---"만 남긴 채 **그 줄을 통째로 버린다**.

    그래서 쓰기 전에 스트림 인코딩으로 한 번 왕복시켜 표현 불가 문자만 대체한다.
    (파일 싱크는 utf-8로 열어 원문 그대로 남으므로, 여기서 잃는 것은 콘솔 표시뿐.)
    """

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - 부분 커버
        try:
            message = self.format(record)
            stream = self.stream
            encoding = getattr(stream, "encoding", None)
            if encoding:
                message = message.encode(encoding, "replace").decode(encoding, "replace")
            stream.write(message + self.terminator)
            self.flush()
        except Exception:  # noqa: BLE001 - 로깅이 애플리케이션을 죽이면 안 된다
            self.handleError(record)


def _log_level(env: dict[str, str] | None = None) -> int:
    """``SWING_TRADER_LOG_LEVEL`` — 파일 싱크 레벨(기본 INFO)."""
    source = os.environ if env is None else env
    raw = source.get(ENV_LOG_LEVEL, "").strip().upper()
    resolved = logging.getLevelNamesMapping().get(raw) if raw else None
    return resolved if isinstance(resolved, int) else FILE_LOG_LEVEL


def configure_logging(
    cache_dir: Path | str,
    *,
    env: dict[str, str] | None = None,
    force: bool = False,
) -> Path | None:
    """회전 파일 싱크 + 조용한 콘솔을 루트 로거에 단다. 로그 파일 경로를 반환.

    ``force=False``인 채 pytest 안에서 부르면 **아무것도 하지 않고 None**을
    반환한다 — 테스트가 실 로그 파일을 잡고 있으면 tmp 정리·격리가 어그러지고,
    무엇보다 로그 싱크는 스케줄러와 같은 "운영 배선"이라 대칭으로 다룬다.

    두 번 불러도 안전하다(핸들러 중복 부착 없음).
    """
    if under_test(env) and not force:
        return None

    root = logging.getLogger()
    existing = {getattr(h, "name", None): h for h in root.handlers}
    file_level = _log_level(env)
    root.setLevel(min(file_level, CONSOLE_LOG_LEVEL))

    if CONSOLE_HANDLER_NAME not in existing:
        console = ConsoleHandler()
        console.name = CONSOLE_HANDLER_NAME
        console.setLevel(CONSOLE_LOG_LEVEL)
        console.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(console)

    installed = existing.get(FILE_HANDLER_NAME)
    if installed is not None:
        return Path(getattr(installed, "baseFilename", ""))

    path = Path(cache_dir) / LOG_DIR_NAME / LOG_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.name = FILE_HANDLER_NAME
    file_handler.setLevel(file_level)
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(file_handler)

    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    return path
