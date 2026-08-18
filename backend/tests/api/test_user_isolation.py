"""사용자 간 격리 — **이 파일이 이슈 14의 완료 기준이다**.

루트 conftest의 로그인 픽스처가 "우회가 아니라 진짜 로그인"인 것처럼, 이 파일은
"격리가 실제로 걸려 있다"를 별도로 못 박는다. 여기가 깨지면 사용자 A의 전략이
사용자 B에게 보이는 상태다.

교차 확인은 전부 **HTTP 표면**에서 한다 — 저장소 객체를 직접 비교하면 "라우트가
정말 그 저장소를 쓰는가"를 건너뛰게 된다.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from swing_trader.main import app

SPEC = {"nodes": [], "edges": []}


@pytest.fixture
def owner_client(client):
    return client


@pytest.fixture
def member_client(client, as_member):
    """같은 앱, 같은 게이트 — 쿠키만 멤버 것."""
    return as_member(TestClient(app))


# ── 워크스페이스 ────────────────────────────────────────────────────────────


def test_workspace_created_by_owner_is_invisible_to_member(owner_client, member_client):
    r = owner_client.put(
        "/workspaces/user/secret-alpha", json={"spec": SPEC, "label": "내 전략"}
    )
    assert r.status_code == 200

    assert member_client.get("/workspaces/user/secret-alpha").status_code == 404
    assert member_client.get("/workspaces?prefix=user").json() == []
    # 소유자에게는 그대로 보인다
    assert owner_client.get("/workspaces/user/secret-alpha").json()["label"] == "내 전략"


def test_same_workspace_name_does_not_collide_across_users(owner_client, member_client):
    owner_client.put("/workspaces/user/shared-name", json={"spec": SPEC, "label": "소유자"})
    member_client.put("/workspaces/user/shared-name", json={"spec": SPEC, "label": "멤버"})

    assert owner_client.get("/workspaces/user/shared-name").json()["label"] == "소유자"
    assert member_client.get("/workspaces/user/shared-name").json()["label"] == "멤버"


def test_member_delete_cannot_reach_owner_workspace(owner_client, member_client):
    owner_client.put("/workspaces/claude/keepme", json={"spec": SPEC})
    assert member_client.delete("/workspaces/claude/keepme").status_code == 404
    assert owner_client.get("/workspaces/claude/keepme").status_code == 200


def test_draft_mirror_is_per_user(owner_client, member_client):
    owner_client.put("/draft", json={"spec": {"nodes": [{"id": "o", "type": "t", "params": {}}], "edges": []}})
    assert member_client.get("/draft").status_code == 404
    member_client.put("/draft", json={"spec": {"nodes": [{"id": "m", "type": "t", "params": {}}], "edges": []}})
    assert owner_client.get("/draft").json()["spec"]["nodes"][0]["id"] == "o"
    assert member_client.get("/draft").json()["spec"]["nodes"][0]["id"] == "m"


# ── 실행 이력 ───────────────────────────────────────────────────────────────


def _record_run(stores_obj, workspace: str):
    from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec

    spec = PipelineSpec.model_validate({"nodes": [], "edges": []})
    result = PipelineResult(node_results={}, terminal_node_ids=[])
    return stores_obj.run_history.record(spec, result, workspace=workspace)


def test_run_history_list_is_per_user(owner_client, member_client, stores, member_stores):
    _record_run(stores, "user/mine")
    _record_run(member_stores, "user/mine")

    assert len(owner_client.get("/run-history?workspace=user/mine").json()) == 1
    assert len(member_client.get("/run-history?workspace=user/mine").json()) == 1


def test_run_detail_by_id_cannot_cross_users(owner_client, member_client, stores):
    """감사 §2.4의 구멍 — `GET /run-history/{run_id}`는 캔버스 키를 몰라도 읽혔다.

    이제 조회 대상 자체가 그 사용자의 이력이라 **남의 run_id는 존재하지 않는다**.
    """
    rec = _record_run(stores, "user/mine")
    assert owner_client.get(f"/run-history/{rec.run_id}").status_code == 200
    assert member_client.get(f"/run-history/{rec.run_id}").status_code == 404


# ── AI 대화 ─────────────────────────────────────────────────────────────────


def test_chat_conversations_are_per_user(owner_client, member_client):
    created = owner_client.post("/chat/conversations", json={"workspace": "draft"})
    assert created.status_code == 200

    assert member_client.get("/chat/conversations?workspace=draft").json() == {
        "active": None,
        "conversations": [],
    }
    assert len(owner_client.get("/chat/conversations?workspace=draft").json()["conversations"]) == 1


def test_chat_history_does_not_leak(owner_client, member_client):
    owner_client.post("/chat/conversations", json={"workspace": "draft"})
    assert member_client.get("/chat/history?workspace=draft").json() == []


# ── 저장소 배치 ─────────────────────────────────────────────────────────────


def test_each_user_gets_its_own_directory(owner_client, member_client, stores, member_stores):
    owner_client.put("/workspaces/user/a", json={"spec": SPEC})
    member_client.put("/workspaces/user/a", json={"spec": SPEC})

    assert stores.root != member_stores.root
    assert stores.root.name == "testowner"
    assert member_stores.root.name == "testmember"
    assert (stores.root / "workspaces" / "user" / "a.json").exists()
    assert (member_stores.root / "workspaces" / "user" / "a.json").exists()


def test_market_data_cache_is_not_split_per_user(stores, member_stores):
    """**공유해야 하는 것은 공유한다** — 시장 데이터는 사용자 디렉토리에 없다.

    쪼개면 KIS 호출이 사용자 수만큼 늘어 레이트 한도를 때린다(스펙 제약).
    """
    for root in (stores.root, member_stores.root):
        for shared in ("ohlcv_v2", "investor_v3", "index_ohlcv_v2", "issue_judge"):
            assert not (root / shared).exists()


# ── 설정 분리 (이슈 14 C항) ─────────────────────────────────────────────────


def test_chat_model_is_personal(owner_client, member_client):
    owner_client.put("/settings", json={"chat_model": "claude-opus-4-5"})
    assert owner_client.get("/settings").json()["chat_model"] == "claude-opus-4-5"
    assert member_client.get("/settings").json()["chat_model"] != "claude-opus-4-5"


def test_max_inflight_is_global_and_owner_only(owner_client, member_client):
    assert owner_client.put("/settings", json={"max_inflight": 3}).status_code == 200
    # 멤버에게도 **보인다**(공유 자원이니까) — 다만 바꾸지 못한다.
    assert member_client.get("/settings").json()["max_inflight"] == 3
    denied = member_client.put("/settings", json={"max_inflight": 7})
    assert denied.status_code == 403
    assert owner_client.get("/settings").json()["max_inflight"] == 3
    # UI가 잠금 표시에 쓰는 신호
    assert owner_client.get("/settings").json()["max_inflight_editable"] is True
    assert member_client.get("/settings").json()["max_inflight_editable"] is False


def test_member_can_still_change_personal_settings(member_client):
    r = member_client.put("/settings", json={"chat_turn_timeout_sec": 120})
    assert r.status_code == 200
    assert member_client.get("/settings").json()["chat_turn_timeout_sec"] == 120


# ── 파일 출력 경계 배선 (이슈 14 D항) ──────────────────────────────────────
# 샌드박스 규칙 자체는 tests/nodes/test_output_sandbox.py가 검증한다. 여기서
# 고정하는 것은 **배선**이다 — API·WS 실행이 사용자 루트를 안 실으면 노드는
# 예전 동작(임의 경로 쓰기)으로 조용히 되돌아간다.

_EXCEL_ESCAPE_SPEC = {
    "nodes": [
        {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
        {"id": "out", "type": "excel_download", "params": {"filename": "../../escaped.xlsx"}},
    ],
    "edges": [{"source": "src", "target": "out"}],
}


def test_post_pipeline_run_enforces_the_output_sandbox(owner_client, tmp_path):
    res = owner_client.post("/pipeline/run", json=_EXCEL_ESCAPE_SPEC)
    assert res.status_code >= 400
    assert "상위 폴더" in res.text


def test_ws_pipeline_run_enforces_the_output_sandbox(owner_client):
    with owner_client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": _EXCEL_ESCAPE_SPEC, "workspace": "draft"})
        while True:
            ev = ws.receive_json()
            if ev["type"] in ("fatal", "done", "cancelled"):
                break
    assert ev["type"] == "fatal"
    assert "상위 폴더" in ev["message"]


# ── 게이트가 여전히 걸려 있다 (우회 회귀 가드) ──────────────────────────────


def test_isolation_is_not_a_bypass_anonymous_still_gets_401(client, anonymous):
    """이 파일의 픽스처가 "격리는 됐지만 인증은 풀렸다"로 변질되지 않게 한다."""
    anon = anonymous(TestClient(app))
    assert anon.get("/workspaces?prefix=user").status_code == 401
    assert anon.get("/run-history?workspace=draft").status_code == 401
    assert anon.get("/chat/conversations").status_code == 401
