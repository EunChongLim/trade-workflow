"""프로덕션 기동 진입점 — 단일 워커·단일 오리진 (이슈 17 C·E항).

    uv run python -m swing_trader.serve            # 127.0.0.1:8000 (기본, 로컬 전용)
    uv run python -m swing_trader.serve --host 0.0.0.0   # 외부 노출 (명시적 opt-in)

개발 기동(``uvicorn --reload``)은 그대로 두고, 이 파일은 **빌드된 프론트를 함께
서빙하는 단일 프로세스**를 띄운다.

## 왜 별도 진입점인가 — 워커 수를 코드로 못 박기 위해

``uvicorn`` CLI를 그대로 쓰면 다음 사람이 성능을 이유로 ``--workers 4``를 붙일 수
있고, 그 순간 저장소들의 ``threading.Lock``이 프로세스 경계로 갈려 **원자적 쓰기가
조용히 깨진다**(deployment.py 참조). 여기서는 워커 수를 상수로 고정하고
``--workers``를 **거부**한다 — 실수로 지나칠 수 없게.

## `.cache/` 는 cwd 상대다

저장소 경로 규약이 cwd 기준 ``.cache/``이므로 **``backend/`` 에서 실행**해야
기존 데이터를 그대로 본다(run.ps1이 그렇게 한다). 프론트 빌드 위치는 반대로
패키지 기준 절대경로라 cwd와 무관하다(static_site.py).
"""

from __future__ import annotations

import argparse
import sys

from .deployment import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    SUPPORTED_WORKERS,
    bind_host,
    bind_port,
    cookie_secure_enabled,
    is_loopback,
    startup_warnings,
)

APP_IMPORT_STRING = "swing_trader.main:app"

# ⚠️ 콘솔 출력 문구는 cp949(한국어 Windows 기본 코드 페이지)로 인코딩 가능해야
# 한다 — em dash 하나 때문에 기동이 UnicodeEncodeError로 죽는 것을 실측했다.
# tests/test_serve.py가 이 상수들을 인코딩해 본다.
WORKERS_REJECTED = (
    "--workers 는 지원하지 않습니다. 이 앱의 동시성 방어는 전부 프로세스 안의 "
    "threading.Lock 이라 워커를 늘리면 설정/세션/워크스페이스/원장의 원자적 쓰기가 "
    "깨집니다. 워커를 늘리려면 먼저 락을 프로세스 밖으로 옮기세요."
)
BANNER_WORKERS = "워커 {workers}개 고정 (단일 워커 전용 - deployment.py 참조)"
BANNER_LOCAL = "바인드 {host} - 이 머신에서만 접속 가능합니다."


def emit(text: str, *, stream=None) -> None:
    """콘솔 인코딩이 못 담는 글자가 섞여도 **서버를 죽이지 않는** 출력.

    상수들은 cp949 안전 범위로 관리하지만, 안내 문구 하나가 서버 기동을 중단시키는
    일은 다시 없어야 한다. 인코딩 실패 시 표현 불가 문자만 대체하고 계속 간다.
    """
    target = stream or sys.stdout
    try:
        print(text, file=target)
    except UnicodeEncodeError:  # pragma: no cover - 콘솔 코드 페이지 의존
        encoding = getattr(target, "encoding", None) or "ascii"
        print(text.encode(encoding, "replace").decode(encoding), file=target)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="swing_trader.serve",
        description="swing-trader 프로덕션 기동 (단일 워커 · 프론트 빌드 동시 서빙)",
    )
    parser.add_argument("--host", default=None, help=f"바인드 주소 (기본 {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=None, help=f"포트 (기본 {DEFAULT_PORT})")
    return parser


def banner(host: str, port: int) -> list[str]:
    reachable = "localhost" if host == "0.0.0.0" else host
    lines = [
        f"swing-trader http://{reachable}:{port}",
        BANNER_WORKERS.format(workers=SUPPORTED_WORKERS),
    ]
    if is_loopback(host):
        lines.append(BANNER_LOCAL.format(host=host))
    return lines


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a == "--workers" or a.startswith("--workers=") or a == "-w" for a in args):
        emit(f"[중단] {WORKERS_REJECTED}", stream=sys.stderr)
        return 2

    parsed = build_parser().parse_args(args)
    host = parsed.host or bind_host(argv=[])
    port = parsed.port or bind_port(argv=[])

    for line in banner(host, port):
        emit(f"    {line}")
    for warning in startup_warnings(
        host=host, workers=SUPPORTED_WORKERS, cookie_secure=cookie_secure_enabled()
    ):
        emit(f"    ! [배포 경고] {warning}", stream=sys.stderr)

    import uvicorn

    # workers 인자를 **주지 않는다** — uvicorn 기본이 단일 프로세스다.
    uvicorn.run(APP_IMPORT_STRING, host=host, port=port)
    return 0


if __name__ == "__main__":  # pragma: no cover - 프로세스 진입점
    raise SystemExit(main())
