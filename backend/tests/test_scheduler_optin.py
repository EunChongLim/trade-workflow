"""무인 잡은 **명시 옵트인**에서만 뜬다 (루프 3 차단 이슈 A).

## 왜 이 파일이 존재하는가

`TestClient(app)`의 컨텍스트는 lifespan을 돌리고, lifespan은 `BackgroundScheduler`에
``date`` 잡 두 개(발굴·발주 기동 catch-up)를 걸어 **즉시 실행**했다. 그 잡이 받는
``trade_client``는 fake가 아니라 **실 KIS 모의계좌 클라이언트**이고, ``settings``·
``ledger``도 cwd 상대 ``.cache/``의 실물이었다. 자동매매 활성 스펙이 하나라도 있는
순간 `pytest` 한 번이

  - 정규장 시간대면 → 어제 ``pending`` 의도로 **실제 주문**을 내고,
  - 15:40 이후면 → 거래일을 "처리됨"으로 찍어 **그날 정규 실행을 훔치고**,
  - 파이프라인이 터지면 → **실 ``settings.json``에 트레이딩 중지**를 기록한다.

이 파일이 못 박는 계약은 하나다: **테스트는 스케줄러를 띄우지 않는다.**
그리고 그 대가로 프로덕션이 조용히 꺼지지 않도록, 반대편(``serve.py``가 켠다)도
같이 못 박는다 — 옵트인이 "아무도 안 켜는 기능"이 되면 그게 더 나쁜 사고다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from swing_trader import serve
from swing_trader.deployment import (
    ENV_SCHEDULER,
    resolve_cache_dir,
    scheduler_enabled,
)


@pytest.fixture
def tick_spies(monkeypatch):
    """발굴·발주 틱을 감시자로 교체 — 한 번이라도 불리면 기록된다.

    lifespan이 ``from .autotrade.scheduler import eod_tick`` 형태로 **호출 시점에**
    모듈에서 가져오므로, 모듈 속성 교체가 실제 배선을 그대로 덮는다.
    """
    import swing_trader.autotrade.execute as execute_mod
    import swing_trader.autotrade.scheduler as scheduler_mod

    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        scheduler_mod,
        "eod_tick",
        lambda **kw: calls.append(("eod", kw.get("trade_client") is not None)) or "spy",
    )
    monkeypatch.setattr(
        execute_mod,
        "execution_tick",
        lambda **kw: calls.append(("exec", kw.get("trade_client") is not None)) or "spy",
    )
    return calls


def test_test_client_never_starts_the_unattended_scheduler(tick_spies):
    """이 작업의 핵심 산출물 — pytest가 무인 잡을 발화시키지 않는다."""
    from swing_trader.main import app

    with TestClient(app) as client:
        client.get("/health")

    assert getattr(app.state, "scheduler", None) is None
    # 기동 catch-up은 비동기가 아니라 즉시 실행이었다 — 스케줄러가 없으면 0건이다.
    assert tick_spies == []


def test_lifespan_writes_to_the_injected_cache_dir_not_the_real_one(tmp_path, monkeypatch):
    """lifespan의 ``.cache/``는 주입 가능하다 — 테스트가 실 데이터에 닿지 않는다."""
    from swing_trader.main import app

    injected = tmp_path / "injected-cache"
    monkeypatch.setenv("SWING_TRADER_CACHE_DIR", str(injected))

    with TestClient(app) as client:
        client.get("/health")

    assert Path(app.state.cache_dir) == injected
    # PaperLedger는 생성 시점에 DB 파일을 만든다 — 주입한 뿌리에 실물이 생겼다는 증거.
    assert (injected / "swing-trader.db").exists()


def test_scheduler_is_off_unless_explicitly_opted_in():
    """기본은 꺼짐. 켜는 것은 **명시 결정**이다."""
    assert scheduler_enabled(env={}) is False
    assert scheduler_enabled(env={ENV_SCHEDULER: "0"}) is False
    assert scheduler_enabled(env={ENV_SCHEDULER: "false"}) is False
    assert scheduler_enabled(env={ENV_SCHEDULER: "1"}) is True
    assert scheduler_enabled(env={ENV_SCHEDULER: "true"}) is True
    assert scheduler_enabled(env={ENV_SCHEDULER: "yes"}) is True


def test_pytest_cannot_opt_in_even_by_env():
    """2중 안전장치 — 테스트 프로세스에서는 옵트인 플래그가 있어도 뜨지 않는다.

    누군가 셸에 플래그를 켜 둔 채 `pytest`를 돌리는 것이 가장 그럴듯한 사고
    경로다. 그때 실 주문이 나가면 안 된다.
    """
    assert scheduler_enabled(env={ENV_SCHEDULER: "1", "PYTEST_CURRENT_TEST": "x"}) is False


def test_production_entrypoint_turns_the_scheduler_on(monkeypatch):
    """옵트인이 "아무도 안 켜는 기능"이 되지 않게 — serve.py가 켠다."""
    import uvicorn

    monkeypatch.delenv(ENV_SCHEDULER, raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: None)

    assert serve.main([]) == 0

    import os

    assert scheduler_enabled(env={ENV_SCHEDULER: os.environ[ENV_SCHEDULER]}) is True


def test_production_entrypoint_respects_an_explicit_opt_out(monkeypatch):
    """서빙만 하고 매매는 끄고 싶은 날 — 플래그를 0으로 두면 serve도 덮지 않는다."""
    import os

    import uvicorn

    monkeypatch.setenv(ENV_SCHEDULER, "0")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: None)

    assert serve.main([]) == 0
    assert os.environ[ENV_SCHEDULER] == "0"


def test_cache_dir_defaults_to_the_cwd_relative_convention():
    """주입이 없으면 종전 규약(cwd 상대 ``.cache/``) 그대로다."""
    assert resolve_cache_dir(env={}) == Path(".cache")
    assert resolve_cache_dir(env={"SWING_TRADER_CACHE_DIR": "/tmp/x"}) == Path("/tmp/x")
