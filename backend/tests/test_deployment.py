"""배포 형태 — 바인드·오리진·워커 경고 (이슈 17 B·C항).

여기서 지키려는 계약은 하나로 요약된다: **아무것도 설정하지 않으면 지금까지와
똑같이 로컬에서 뜬다.** 외부 노출은 명시적 opt-in이고, opt-in 하는 순간
"HTTPS는 네가 프록시에서 끝내라 / 쿠키가 평문이다"가 기동 로그에 뜬다.
"""

from __future__ import annotations

import logging

import pytest

from swing_trader.deployment import (
    CONSOLE_MESSAGES,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEV_ORIGIN,
    MULTI_WORKER_WARNING,
    NON_LOOPBACK_WARNING,
    PLAINTEXT_COOKIE_WARNING,
    SUPPORTED_WORKERS,
    bind_host,
    bind_port,
    cookie_secure_enabled,
    cors_origins,
    extra_origins,
    is_loopback,
    log_startup_warnings,
    startup_warnings,
    worker_count,
)


# ── 기본은 로컬 (이 파일에서 가장 중요한 단언) ──


def test_defaults_are_local_only():
    assert DEFAULT_HOST == "127.0.0.1"
    assert bind_host(argv=[], env={}) == "127.0.0.1"
    assert bind_port(argv=[], env={}) == DEFAULT_PORT
    assert is_loopback(bind_host(argv=[], env={}))


@pytest.mark.parametrize(
    "host,expected",
    [
        ("127.0.0.1", True),
        ("127.0.0.53", True),
        ("localhost", True),
        ("::1", True),
        ("[::1]", True),
        ("0.0.0.0", False),
        ("192.168.0.10", False),
        ("example.com", False),
        ("", False),
    ],
)
def test_is_loopback(host, expected):
    assert is_loopback(host) is expected


# ── 바인드 추정 — env 와 argv 두 경로 ──


def test_bind_host_reads_env_opt_in():
    assert bind_host(argv=[], env={"SWING_TRADER_HOST": "0.0.0.0"}) == "0.0.0.0"


def test_bind_host_also_sees_uvicorn_cli_flags():
    """``uvicorn --host 0.0.0.0`` 직접 실행도 경고 대상이어야 한다."""
    assert bind_host(argv=["--host", "0.0.0.0"], env={}) == "0.0.0.0"
    assert bind_host(argv=["--host=10.0.0.5"], env={}) == "10.0.0.5"


def test_bind_port_falls_back_on_garbage():
    assert bind_port(argv=[], env={"SWING_TRADER_PORT": "not-a-port"}) == DEFAULT_PORT
    assert bind_port(argv=[], env={"SWING_TRADER_PORT": "0"}) == DEFAULT_PORT
    assert bind_port(argv=[], env={"SWING_TRADER_PORT": "9000"}) == 9000
    assert bind_port(argv=["--port", "9100"], env={}) == 9100


# ── CORS — 하드코딩 제거하되 기본 동작 유지 ──


def test_cors_default_matches_the_previous_hardcoded_value():
    assert cors_origins(env={}) == [DEV_ORIGIN]


def test_cors_extends_with_the_same_variable_the_csrf_gate_uses():
    """이슈 13의 ``SWING_TRADER_ALLOWED_ORIGINS``와 **한 변수**를 공유한다."""
    env = {"SWING_TRADER_ALLOWED_ORIGINS": "https://a.example, https://b.example"}
    assert extra_origins(env) == ["https://a.example", "https://b.example"]
    assert cors_origins(env) == [DEV_ORIGIN, "https://a.example", "https://b.example"]


def test_cors_does_not_duplicate_the_dev_origin():
    env = {"SWING_TRADER_ALLOWED_ORIGINS": DEV_ORIGIN}
    assert cors_origins(env) == [DEV_ORIGIN]


def test_the_gate_and_cors_read_the_same_variable():
    """중복·충돌 없이 하나로 정리됐다는 증거 (스펙 B항 마지막 줄)."""
    import os

    from swing_trader.accounts.gate import extra_allowed_origins

    os.environ["SWING_TRADER_ALLOWED_ORIGINS"] = "https://shared.example"
    try:
        assert "https://shared.example" in extra_allowed_origins()
        assert "https://shared.example" in cors_origins()
    finally:
        os.environ.pop("SWING_TRADER_ALLOWED_ORIGINS", None)


# ── 쿠키 Secure ──


def test_cookie_secure_is_off_by_default_and_opt_in():
    assert cookie_secure_enabled(env={}) is False
    for truthy in ("1", "true", "TRUE", "yes"):
        assert cookie_secure_enabled(env={"SWING_TRADER_COOKIE_SECURE": truthy}) is True
    assert cookie_secure_enabled(env={"SWING_TRADER_COOKIE_SECURE": "0"}) is False


def test_the_cookie_writer_reads_this_one_function(monkeypatch):
    """보안 플래그의 판정처가 둘이 되지 않았는지 — 쿠키 발급 쪽에서 확인."""
    from swing_trader.api.accounts import _cookie_secure

    monkeypatch.setenv("SWING_TRADER_COOKIE_SECURE", "1")
    assert _cookie_secure() is True
    monkeypatch.delenv("SWING_TRADER_COOKIE_SECURE")
    assert _cookie_secure() is False


# ── 워커 수 (C항) ──


def test_worker_count_defaults_to_one():
    assert worker_count(argv=[], env={}) == SUPPORTED_WORKERS


@pytest.mark.parametrize(
    "argv,env",
    [
        (["--workers", "4"], {}),
        (["--workers=4"], {}),
        (["-w", "4"], {}),
        ([], {"WEB_CONCURRENCY": "4"}),
    ],
)
def test_worker_count_detects_every_way_of_asking_for_more(argv, env):
    assert worker_count(argv=argv, env=env) == 4


# ── 기동 경고 ──


def test_no_warnings_in_the_default_local_setup():
    assert startup_warnings(host="127.0.0.1", workers=1, cookie_secure=False) == []


def test_non_loopback_bind_warns_about_reverse_proxy_and_plaintext_cookies():
    messages = startup_warnings(host="0.0.0.0", workers=1, cookie_secure=False)
    assert messages == [
        NON_LOOPBACK_WARNING.format(host="0.0.0.0"),
        PLAINTEXT_COOKIE_WARNING,
    ]
    assert "리버스 프록시" in messages[0]
    assert "SWING_TRADER_COOKIE_SECURE" in messages[1]


def test_cookie_warning_disappears_once_secure_is_on():
    messages = startup_warnings(host="0.0.0.0", workers=1, cookie_secure=True)
    assert messages == [NON_LOOPBACK_WARNING.format(host="0.0.0.0")]


def test_multiple_workers_warn_loudly():
    messages = startup_warnings(host="127.0.0.1", workers=4, cookie_secure=False)
    assert messages == [MULTI_WORKER_WARNING.format(workers=4)]
    assert "threading.Lock" in messages[0]


def test_log_startup_warnings_actually_logs(monkeypatch, caplog):
    monkeypatch.setattr("sys.argv", ["uvicorn", "--host", "0.0.0.0", "--workers", "3"])
    monkeypatch.delenv("SWING_TRADER_COOKIE_SECURE", raising=False)
    with caplog.at_level(logging.WARNING, logger="swing_trader.deployment"):
        messages = log_startup_warnings()
    assert len(messages) == 3
    assert "배포 경고" in caplog.text
    assert "0.0.0.0" in caplog.text


def test_console_messages_survive_a_korean_windows_console():
    """실측한 사고 — em dash 하나가 프로덕션 기동을 UnicodeEncodeError로 죽였다.

    한국어 Windows의 기본 콘솔 코드 페이지는 cp949이고 거기엔 ``—``(U+2014)나
    ``⚠``가 없다. 기동 배너·경고는 **콘솔로 나가는 문자열**이므로 여기서 막는다.
    (JSON 응답·로그 파일은 UTF-8이라 해당 없음 — 콘솔 문구만 대상이다.)
    """
    from swing_trader.serve import (
        BANNER_LOCAL,
        BANNER_LOG,
        BANNER_SCHEDULER_OFF,
        BANNER_SCHEDULER_ON,
        BANNER_WORKERS,
        WORKERS_REJECTED,
    )

    console = list(CONSOLE_MESSAGES) + [
        BANNER_LOCAL,
        BANNER_WORKERS,
        WORKERS_REJECTED,
        # 스케줄러 온오프·로그 위치도 기동 화면에 나간다 (루프 3 차단 이슈 A·C).
        BANNER_SCHEDULER_ON,
        BANNER_SCHEDULER_OFF,
        BANNER_LOG,
    ]
    for text in console:
        text.format(host="0.0.0.0", workers=4, path=r"C:\x\.cache\logs").encode("cp949")


def test_the_warning_hook_sits_in_lifespan():
    """어떤 진입점으로 떴든(serve.py / uvicorn 직접) 경고가 나오려면 lifespan이어야 한다.

    여기서는 배선 자체를 본다: lifespan 본문이 이 훅을 부르고, 그 훅이 deployment의
    것과 같은 객체인가. (예전에는 "lifespan을 돌리면 스케줄러가 함께 뜨고 cwd
    ``.cache/``에 쓴다"가 이 우회의 이유였다. 루프 3 차단 이슈 A 이후 그 두 가지는
    각각 옵트인·주입으로 갈렸고, lifespan을 실제로 돌리는 검증은
    ``tests/test_scheduler_optin.py``가 한다.)
    """
    import inspect

    import swing_trader.deployment as deployment
    import swing_trader.main as main_module

    assert main_module.log_startup_warnings is deployment.log_startup_warnings
    assert "log_startup_warnings()" in inspect.getsource(main_module.lifespan)
