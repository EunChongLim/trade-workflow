"""로그가 **실제로 어딘가에 남는다** (루프 3 차단 이슈 C / 감사 P0 #7).

직전 작업이 무인 EOD·발주 경로에 넣은 ``EOD 틱 시작/종료``·``의도 선점``·
``발주 완료`` 로그는 전량 폐기되고 있었다 — 저장소 어디에도 ``basicConfig``/
``dictConfig``/``FileHandler``가 없어 루트 로거는 핸들러 0개·레벨 WARNING이었고,
``uvicorn.run``의 기본 설정은 ``uvicorn*`` 로거만 구성한다. 무인 운영에서 로그는
**사후 재구성의 유일한 근거**라 이건 기능 미달이다.

여기서 못 박는 계약:
  1. INFO가 **파일에 남는다**(재기동해도 사라지지 않는다).
  2. 콘솔은 조용하다(WARNING 이상만).
  3. 한국어 Windows 콘솔(cp949)이 못 담는 글자가 섞여도 **죽지 않는다** —
     이 저장소에서 em dash가 기동을 두 번 죽인 전력이 있다.
"""

from __future__ import annotations

import logging

import pytest

from swing_trader.deployment import (
    CONSOLE_LOG_LEVEL,
    LOG_BACKUP_COUNT,
    LOG_DIR_NAME,
    LOG_FILE_NAME,
    LOG_MAX_BYTES,
    ConsoleHandler,
    configure_logging,
)


@pytest.fixture(autouse=True)
def restore_root_logging():
    """루트 로거를 테스트 전 상태로 되돌린다(핸들러는 닫아 tmp 정리를 막지 않게)."""
    root = logging.getLogger()
    before = list(root.handlers)
    level = root.level
    yield
    for handler in list(root.handlers):
        if handler not in before:
            root.removeHandler(handler)
            handler.close()
    root.handlers[:] = before
    root.setLevel(level)


def test_info_logs_land_in_a_file_under_the_cache_dir(tmp_path):
    path = configure_logging(tmp_path, force=True)

    assert path == tmp_path / LOG_DIR_NAME / LOG_FILE_NAME
    logging.getLogger("swing_trader.autotrade.scheduler").info(
        "EOD 틱 시작 - trade_day=2026-08-18 trigger=cron"
    )

    assert "EOD 틱 시작" in path.read_text(encoding="utf-8")


def test_console_stays_quiet_but_warnings_get_through(tmp_path, capsys):
    configure_logging(tmp_path, force=True)
    log = logging.getLogger("swing_trader.test")

    log.info("조용해야 하는 진행 로그")
    log.warning("사용자가 봐야 하는 경고")

    err = capsys.readouterr().err
    assert "조용해야 하는 진행 로그" not in err
    assert "사용자가 봐야 하는 경고" in err
    assert CONSOLE_LOG_LEVEL == logging.WARNING


def test_console_survives_a_cp949_console(tmp_path):
    """em dash 하나로 기동이 죽는 사고를 다시 내지 않는다."""

    class Cp949Stream:
        encoding = "cp949"

        def __init__(self) -> None:
            self.written: list[str] = []

        def write(self, text: str) -> None:
            text.encode(self.encoding)  # 실제 콘솔과 같은 실패 지점
            self.written.append(text)

        def flush(self) -> None:
            pass

    stream = Cp949Stream()
    handler = ConsoleHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))

    handler.emit(
        logging.LogRecord(
            "swing_trader.test", logging.WARNING, __file__, 1, "EOD 무동작 — 중지", (), None
        )
    )

    assert stream.written  # 삼켜지지도, 터지지도 않았다
    assert "EOD 무동작" in stream.written[0]


def test_configuring_twice_does_not_duplicate_handlers(tmp_path):
    configure_logging(tmp_path, force=True)
    count = len(logging.getLogger().handlers)

    configure_logging(tmp_path, force=True)

    assert len(logging.getLogger().handlers) == count


def test_pytest_does_not_get_a_file_sink_by_default(tmp_path):
    """테스트가 실 로그 파일을 잡아 두지 않는다 — 로깅 설정도 옵트인 대칭."""
    assert configure_logging(tmp_path, env={"PYTEST_CURRENT_TEST": "x"}) is None
    assert not (tmp_path / LOG_DIR_NAME).exists()


def test_the_sink_is_wired_into_lifespan():
    """어떤 진입점으로 떴든(serve.py / uvicorn 직접) 로그가 남으려면 lifespan이어야 한다.

    lifespan 안에서 실제로 파일이 생기는지는 여기서 볼 수 없다 — 테스트 프로세스는
    파일 싱크를 받지 않기 때문이다(위 계약). 그래서 배선 자체를 본다:
    ``tests/test_deployment.py``의 기동 경고 훅 검증과 같은 방식.
    """
    import inspect

    import swing_trader.deployment as deployment
    import swing_trader.main as main_module

    assert main_module.configure_logging is deployment.configure_logging
    assert "configure_logging(cache_dir)" in inspect.getsource(main_module.lifespan)


def test_rotation_is_bounded():
    """무인 운영이라 무한 증가하면 안 된다 — 상한이 있다."""
    assert LOG_MAX_BYTES * (LOG_BACKUP_COUNT + 1) <= 20_000_000
    assert LOG_BACKUP_COUNT >= 1
