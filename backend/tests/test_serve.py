"""프로덕션 기동 진입점 — 단일 워커 강제 (이슈 17 C·E항).

여기서 지키려는 계약: **성능을 이유로 워커를 늘리는 실수를 그냥 지나칠 수 없다.**
우리 진입점은 아예 거부하고, 우회해서 뜬 경우에는 기동 로그가 크게 경고한다
(경고 쪽은 tests/test_deployment.py).
"""

from __future__ import annotations

import pytest

from swing_trader import serve
from swing_trader.deployment import DEFAULT_HOST, DEFAULT_PORT, SUPPORTED_WORKERS


@pytest.fixture
def fake_uvicorn(monkeypatch):
    """``uvicorn.run``을 가로채 실제 서버를 띄우지 않고 인자만 본다."""
    import uvicorn

    calls: list[tuple[tuple, dict]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: calls.append((a, kw)))
    return calls


def test_default_run_is_local_and_single_worker(fake_uvicorn, monkeypatch):
    monkeypatch.delenv("SWING_TRADER_HOST", raising=False)
    monkeypatch.delenv("SWING_TRADER_PORT", raising=False)
    assert serve.main([]) == 0
    (args, kwargs) = fake_uvicorn[0]
    assert args == (serve.APP_IMPORT_STRING,)
    assert kwargs["host"] == DEFAULT_HOST
    assert kwargs["port"] == DEFAULT_PORT
    # workers 인자를 아예 넘기지 않는다 — uvicorn 기본이 단일 프로세스다.
    assert "workers" not in kwargs
    assert SUPPORTED_WORKERS == 1


def test_external_exposure_is_explicit(fake_uvicorn):
    assert serve.main(["--host", "0.0.0.0", "--port", "9000"]) == 0
    (_, kwargs) = fake_uvicorn[0]
    assert kwargs["host"] == "0.0.0.0"
    assert kwargs["port"] == 9000


def test_env_opt_in_works_too(fake_uvicorn, monkeypatch):
    monkeypatch.setenv("SWING_TRADER_HOST", "0.0.0.0")
    monkeypatch.setenv("SWING_TRADER_PORT", "9100")
    assert serve.main([]) == 0
    (_, kwargs) = fake_uvicorn[0]
    assert kwargs["host"] == "0.0.0.0"
    assert kwargs["port"] == 9100


@pytest.mark.parametrize("flag", [["--workers", "4"], ["--workers=4"], ["-w", "4"]])
def test_multiple_workers_are_refused_not_silently_accepted(flag, fake_uvicorn, capsys):
    """다음 사람이 성능을 이유로 워커를 늘리다 데이터를 깨는 것을 여기서 끊는다."""
    assert serve.main(flag) == 2
    assert fake_uvicorn == []  # 서버가 뜨지 않았다
    assert "threading.Lock" in capsys.readouterr().err


def test_non_loopback_bind_prints_the_deployment_warnings(fake_uvicorn, monkeypatch, capsys):
    monkeypatch.delenv("SWING_TRADER_COOKIE_SECURE", raising=False)
    serve.main(["--host", "0.0.0.0"])
    err = capsys.readouterr().err
    assert "리버스 프록시" in err
    assert "SWING_TRADER_COOKIE_SECURE" in err


def test_local_bind_prints_no_warnings(fake_uvicorn, monkeypatch, capsys):
    monkeypatch.delenv("SWING_TRADER_HOST", raising=False)
    serve.main([])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "이 머신에서만" in captured.out
