"""공유 KIS 예산의 최소 공정성 — 사용자당 동시 실행 상한 (이슈 17 D항).

검증하려는 것은 두 가지뿐이다(스펙: "과도하게 설계하지 말 것"):
  1. 한 사용자가 실행 슬롯을 독점하지 못한다 — **다른 사용자는 영향을 받지 않는다.**
  2. 거절당한 쪽이 **왜 안 되는지 안다** — 멈춘 화면이 아니라 기존 진행률 채널의
     ``fatal`` 이벤트로 이유가 온다.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from swing_trader.run_admission import (
    BUSY_CODE,
    BUSY_MESSAGE,
    MAX_CONCURRENT_RUNS_PER_USER,
    RUN_HTTP_ROUTES,
    RUN_WS_ROUTES,
    RunSlots,
)

# 이 파이프라인은 노드가 없어 데이터 소스를 건드리지 않는다 — 입장 통제만 본다.
EMPTY_SPEC = {"nodes": [], "edges": []}


# ── 카운터 그 자체 ──


def test_slots_allow_up_to_the_limit_then_refuse_immediately():
    slots = RunSlots(limit=1)
    assert slots.try_acquire("alice") is True
    assert slots.try_acquire("alice") is False  # 기다리지 않고 즉시 거절
    slots.release("alice")
    assert slots.try_acquire("alice") is True


def test_one_user_cannot_starve_another():
    """상한의 존재 이유 — 한 사람이 공유 예산을 독점하지 못한다."""
    slots = RunSlots(limit=1)
    assert slots.try_acquire("alice") is True
    assert slots.try_acquire("bob") is True
    assert slots.active("alice") == 1
    assert slots.active("bob") == 1


def test_release_cleans_up_so_the_counter_does_not_grow_forever():
    slots = RunSlots(limit=2)
    slots.try_acquire("alice")
    slots.release("alice")
    assert slots.active("alice") == 0
    assert slots._active == {}


def test_release_is_safe_when_nothing_was_acquired():
    slots = RunSlots()
    slots.release("ghost")
    assert slots.active("ghost") == 0


def test_the_cap_is_one_and_covers_both_run_entry_points():
    assert MAX_CONCURRENT_RUNS_PER_USER == 1
    assert RUN_HTTP_ROUTES == frozenset({("POST", "/pipeline/run")})
    assert RUN_WS_ROUTES == frozenset({"/ws/pipeline/run"})


def test_the_guarded_paths_are_real_registered_routes():
    """경로가 옮겨졌는데 상한만 옛 경로를 지키고 있는 상황을 막는다."""
    from swing_trader.main import app

    http = {(m, r.path) for r in app.routes for m in (getattr(r, "methods", None) or ())}
    ws = {r.path for r in app.routes if getattr(r, "methods", None) is None}
    assert RUN_HTTP_ROUTES <= http
    assert RUN_WS_ROUTES <= ws


# ── 실제 앱에서 ──


@pytest.fixture
def owner_slot_taken(auth_accounts):
    """소유자가 이미 실행 하나를 돌리고 있는 상태.

    ``app.state.run_slots``는 미들웨어가 실제로 쓰는 **바로 그 객체**다 — 테스트용
    복제본이 아니라서 여기서 잡으면 라우트도 막힌다.
    """
    from swing_trader.main import app

    slots = app.state.run_slots
    owner_id = auth_accounts.owner.id
    assert slots.try_acquire(owner_id) is True
    yield slots, owner_id
    slots._active.pop(owner_id, None)


def test_second_http_run_is_refused_with_a_readable_reason(owner_slot_taken):
    from swing_trader.main import app

    res = TestClient(app).post("/pipeline/run", json={"spec": EMPTY_SPEC})
    assert res.status_code == 429
    assert res.json()["code"] == BUSY_CODE
    assert res.json()["detail"] == BUSY_MESSAGE


def test_second_ws_run_gets_a_fatal_event_not_a_dead_socket(owner_slot_taken):
    """핸드셰이크를 거절하면 브라우저엔 close 1006만 남아 이유가 사라진다.

    그래서 연결은 정상 수립하고 **기존 실행 이벤트 채널**로 이유를 흘린다 —
    프론트는 이미 ``fatal``을 결과 패널에 그리므로 새 UI가 필요 없다.
    """
    from swing_trader.main import app

    with TestClient(app).websocket_connect("/ws/pipeline/run") as ws:
        event = json.loads(ws.receive_text())
    assert event["type"] == "fatal"
    assert event["message"] == BUSY_MESSAGE
    assert "동시 실행" in event["message"]


def test_another_user_is_unaffected_while_one_user_is_busy(owner_slot_taken, as_member):
    """공정성의 본체 — 한 사람이 막혀도 다른 사람은 그대로 들어간다.

    (``raise_server_exceptions=False``인 이유: 실행 라우트는 lifespan이 세팅하는
    데이터 소스를 필요로 한다. 여기서 보려는 것은 **입장 통제가 통과시켰는가**뿐이라
    그 뒤 실패는 응답으로 받아 넘긴다.)
    """
    from swing_trader.main import app

    member = as_member(TestClient(app, raise_server_exceptions=False))
    res = member.post("/pipeline/run", json={"spec": EMPTY_SPEC})
    assert res.status_code != 429, res.text


def test_the_slot_is_released_when_a_run_finishes():
    """연속 실행이 두 번째부터 막히면 안 된다 — 슬롯은 실행 종료 시 풀린다.

    실패한 실행에서도 풀려야 한다(``finally``) — 안 그러면 에러 한 번이 그 사용자를
    영구히 잠근다.
    """
    from swing_trader.main import app

    client = TestClient(app, raise_server_exceptions=False)
    for _ in range(3):
        res = client.post("/pipeline/run", json={"spec": EMPTY_SPEC})
        assert res.status_code != 429, res.text
    assert app.state.run_slots._active == {}


def test_non_run_routes_are_not_metered():
    from swing_trader.main import app

    assert TestClient(app).get("/nodes").status_code == 200
    assert app.state.run_slots._active == {}
