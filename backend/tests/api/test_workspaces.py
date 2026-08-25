"""워크스페이스 API — Claude–Canvas 협업 채널 (ADR 0007).

settings API와 동일하게 작은 fake app으로 라우터를 격리 검증 — lifespan과 독립.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from swing_trader.api.workspaces import router as workspaces_router
from swing_trader.nodes import PipelineSpec
from swing_trader.user_data import UserStores

from ..conftest import TEST_OWNER_USERNAME, scoped_app

TEST_OWNER_ID = TEST_OWNER_USERNAME.lower()


# 이슈 14 — 라우터는 이제 "요청 → 사용자 → 그 사용자의 저장소"를 거친다.
# fake app에도 진짜 게이트 + 진짜 사용자 레지스트리를 달고, 저장소는 앱 전역이
# 아니라 **소유자의 것**을 꺼내 쓴다. broker도 사용자별이라 따로 만들지 않는다.
def _app(tmp_path, *, with_broker: bool = False):
    app, _ = scoped_app(workspaces_router, root=tmp_path)
    return app


def _stores(app) -> "UserStores":
    """이 app에서 소유자의 저장소 묶음 — 라우트가 보는 것과 같은 인스턴스."""
    return app.state.user_stores.for_user(TEST_OWNER_ID, is_owner=True)


def test_put_then_get_round_trips(tmp_path):
    """첫 API tracer bullet — PUT한 워크스페이스를 GET으로 라운드트립."""
    app = _app(tmp_path)
    c = TestClient(app)

    spec = {"nodes": [], "edges": []}
    r = c.put(
        "/workspaces/claude/h1",
        json={"spec": spec, "label": "test", "description": "hello"},
    )

    assert r.status_code == 200
    saved = r.json()
    assert saved["namespace"] == "claude"
    assert saved["name"] == "h1"
    assert saved["label"] == "test"
    assert saved["description"] == "hello"
    assert saved["spec"]["nodes"] == []
    assert saved["spec"]["edges"] == []
    assert saved["created_at"] is not None
    assert saved["updated_at"] is not None

    r = c.get("/workspaces/claude/h1")
    assert r.status_code == 200
    assert r.json()["label"] == "test"


def test_put_rejects_unsupported_timeframe(tmp_path):
    """timeframe 정직 가드 (ADR 0013) — 엔진이 못 돌리는 봉 단위는 저장 거부.

    거부 문구에 현재 지원 범위가 담긴다 — 저장이 조용히 성공해 일봉으로
    실행되는 것(조용한 오해)이 이 가드가 막는 결함이다.
    """
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put(
        "/workspaces/user/scalp",
        json={"spec": {"nodes": [], "edges": [], "timeframe": "5m"}},
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "5m" in detail
    assert "D(일봉)" in detail


def test_put_accepts_15m_after_s5(tmp_path):
    # S5 개방의 관측면 — 15m 스펙 저장이 이제 성공한다.
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put(
        "/workspaces/user/intraday",
        json={"spec": {"nodes": [], "edges": [], "timeframe": "15m"}},
    )
    assert r.status_code == 200
    assert r.json()["spec"]["timeframe"] == "15m"


def test_put_invalid_timeframe_is_schema_422(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put(
        "/workspaces/user/x",
        json={"spec": {"nodes": [], "edges": [], "timeframe": "3m"}},
    )
    assert r.status_code == 422  # Literal 밖 값은 pydantic 층에서 거른다


def test_put_without_timeframe_defaults_to_daily(tmp_path):
    """하위호환 — timeframe 없는 기존 페이로드는 D(일봉)로 해석돼 그대로 저장."""
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put("/workspaces/user/legacy", json={"spec": {"nodes": [], "edges": []}})
    assert r.status_code == 200
    assert r.json()["spec"]["timeframe"] == "D"


def test_draft_mirror_stays_lenient_for_timeframe(tmp_path):
    """draft 미러는 작업 중 그래프 관용(스키마 검증만) — timeframe도 안 막는다.

    실행(run)과 저장(PUT /workspaces·write_workspace)이 막는 것으로 충분하고,
    편집 중 상태를 막으면 "골라 보기"가 불가능해진다.
    """
    app = _app(tmp_path)
    c = TestClient(app)
    r = c.put("/draft", json={"spec": {"nodes": [], "edges": [], "timeframe": "15m"}})
    assert r.status_code == 200


def test_get_missing_returns_404(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.get("/workspaces/claude/nonexistent").status_code == 404


def test_namespace_outside_whitelist_returns_422(tmp_path):
    """ADR 0007 결정 2번 — namespace ∈ {user, claude} 화이트리스트.
    그 외 namespace는 PUT/GET 모두 422 (1인용 신뢰 모델 하에 코드 차원 prefix 가드).
    """
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}

    for bad in ("foo", "system", "admin"):
        r = c.put(f"/workspaces/{bad}/x", json={"spec": spec})
        assert r.status_code == 422, f"PUT {bad!r}: {r.status_code}"
        r = c.get(f"/workspaces/{bad}/x")
        assert r.status_code == 422, f"GET {bad!r}: {r.status_code}"


def test_invalid_name_returns_422(tmp_path):
    """이름 규약 ``[a-zA-Z0-9_-]+`` — dot/공백/특수문자 금지.
    path-traversal(`..`/`.env`) 차단. ADR 0007 — 1인용 신뢰 모델 하의 가드.
    """
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}

    # 단일 `.` / `..` / `a/b`는 HTTP path normalize에 잡혀 404 (라우터 자체 차단).
    # 가드는 *라우터를 통과한* 의심스러운 이름을 잡는다.
    for bad in (".env", "a b", "a.b", "a@b", "name;rm"):
        r = c.put(f"/workspaces/claude/{bad}", json={"spec": spec})
        assert r.status_code == 422, f"PUT {bad!r}: {r.status_code}"


def test_windows_reserved_device_names_are_rejected(tmp_path):
    """`CON`/`NUL`/`COM1`… — 이름이 곧 파일명이라 Windows에서 *장치*로 해석된다.

    감사(F-4)에서 `PUT /workspaces/user/CON`은 500도 아닌 **행(hang)** 으로 끝났다
    (`CON.json.tmp` open → WinError 233). 대소문자·GET/DELETE도 같이 막는다.
    """
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}

    for bad in ("CON", "con", "NUL", "PRN", "AUX", "COM1", "lpt9"):
        r = c.put(f"/workspaces/user/{bad}", json={"spec": spec})
        assert r.status_code == 422, f"PUT {bad!r}: {r.status_code}"
        assert "예약" in r.json()["detail"], f"PUT {bad!r}: {r.json()}"
        assert c.get(f"/workspaces/user/{bad}").status_code == 422
        assert c.delete(f"/workspaces/user/{bad}").status_code == 422

    # 예약어를 *포함*할 뿐인 이름은 안전하다 — 과차단 금지.
    assert c.put("/workspaces/user/console", json={"spec": spec}).status_code == 200
    assert c.put("/workspaces/user/com10", json={"spec": spec}).status_code == 200


def test_store_refuses_reserved_names_directly(tmp_path):
    """API를 거치지 않는 호출자(AI 패널 도구 등)도 행 대신 시끄러운 예외를 본다."""
    from swing_trader.workspaces import WorkspaceStore

    store = WorkspaceStore(tmp_path / "ws")
    spec = PipelineSpec(nodes=[], edges=[])

    for bad in ("CON", "nul", "COM3"):
        with pytest.raises(ValueError, match="Reserved device name"):
            store.put("user", bad, spec=spec)
        with pytest.raises(ValueError, match="Reserved device name"):
            store.get("user", bad)
        with pytest.raises(ValueError, match="Reserved device name"):
            store.delete("user", bad)


def test_put_overwrite_snapshots_previous(tmp_path):
    """덮어쓰기 PUT은 직전 상태를 스냅샷으로 백업한다 — 비파괴 저장.

    사용자 실수(오타 이름으로 기존 워크스페이스 upsert) 복구 경로.
    AI 쓰기(chat tools)만 백업하던 비대칭 해소 (.scratch/streamsets-ux/issues/01).
    """

    app = _app(tmp_path)
    snaps = _stores(app).snapshots
    c = TestClient(app)

    c.put(
        "/workspaces/user/h1",
        json={"spec": {"nodes": [], "edges": []}, "label": "원본"},
    )
    assert snaps.count("user", "h1") == 0  # 신규 생성은 백업 대상 아님

    c.put(
        "/workspaces/user/h1",
        json={"spec": {"nodes": [], "edges": []}, "label": "덮어씀"},
    )
    assert snaps.count("user", "h1") == 1

    # 복원하면 직전(원본) 상태로 돌아온다
    store = _stores(app).workspaces
    assert snaps.restore("user", "h1", store) is True
    assert store.get("user", "h1").label == "원본"


def test_put_new_workspace_creates_no_snapshot(tmp_path):
    """신규 생성 PUT은 스냅샷을 만들지 않는다 — save() 호출자 계약 유지."""

    app = _app(tmp_path)
    snaps = _stores(app).snapshots
    c = TestClient(app)

    r = c.put("/workspaces/user/fresh", json={"spec": {"nodes": [], "edges": []}})
    assert r.status_code == 200
    assert snaps.count("user", "fresh") == 0


def test_put_overwrite_without_snapshot_store_still_works(tmp_path):
    """snapshots 미배선 앱(fake app 격리 테스트 등)에서도 PUT은 동작한다."""
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}

    assert c.put("/workspaces/user/h1", json={"spec": spec}).status_code == 200
    assert (
        c.put("/workspaces/user/h1", json={"spec": spec, "label": "v2"}).status_code
        == 200
    )


def test_list_with_prefix_filter(tmp_path):
    """LIST는 ``?prefix=<namespace>`` 필수. 해당 namespace의 ``WorkspaceMeta``만 반환
    (spec 페이로드 없음). ADR 0007 결정 2번.
    """
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}

    c.put("/workspaces/claude/h1", json={"spec": spec, "label": "L1"})
    c.put("/workspaces/claude/h2", json={"spec": spec})
    c.put("/workspaces/user/draft", json={"spec": spec})

    r = c.get("/workspaces?prefix=claude")
    assert r.status_code == 200
    entries = r.json()
    assert {e["name"] for e in entries} == {"h1", "h2"}
    assert all("spec" not in e for e in entries)  # WorkspaceMeta

    r = c.get("/workspaces?prefix=user")
    assert {e["name"] for e in r.json()} == {"draft"}


def test_list_missing_prefix_returns_422(tmp_path):
    """prefix 쿼리 필수 — 미지정 시 422 (FastAPI required query 동작)."""
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.get("/workspaces").status_code == 422


def test_list_invalid_prefix_returns_422(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.get("/workspaces?prefix=foo").status_code == 422


def test_delete_existing_then_get_404(tmp_path):
    """DELETE 후 GET은 404. 성공 응답은 204 No Content."""
    app = _app(tmp_path)
    c = TestClient(app)
    c.put("/workspaces/claude/h1", json={"spec": {"nodes": [], "edges": []}})

    r = c.delete("/workspaces/claude/h1")
    assert r.status_code == 204

    assert c.get("/workspaces/claude/h1").status_code == 404


def test_delete_missing_returns_404(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.delete("/workspaces/claude/nonexistent").status_code == 404


def test_delete_invalid_namespace_returns_422(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.delete("/workspaces/foo/h1").status_code == 422


def test_ws_workspaces_pushes_upsert_event_to_subscriber(tmp_path):
    """WS /ws/workspaces?prefix=claude 구독 후 claude/h1 PUT 시 이벤트 수신.
    ADR 0007 결정 5번 — broker → WS 채널 push.
    """
    app = _app(tmp_path, with_broker=True)
    c = TestClient(app)

    with c.websocket_connect("/ws/workspaces?prefix=claude") as ws:
        # 별 thread로 PUT (WS receive는 같은 스레드 block)
        import threading

        def do_put() -> None:
            c.put(
                "/workspaces/claude/h1",
                json={"spec": {"nodes": [], "edges": []}, "label": "test"},
            )

        threading.Thread(target=do_put, daemon=True).start()

        event = ws.receive_json()
        assert event["type"] == "workspace_upserted"
        assert event["namespace"] == "claude"
        assert event["name"] == "h1"
        assert "updated_at" in event


def test_ws_workspaces_invalid_prefix_closes(tmp_path):
    """ADR 0007 — namespace 화이트리스트(`user`/`claude`) 외 prefix는 close (1008)."""
    app = _app(tmp_path, with_broker=True)
    c = TestClient(app)
    import pytest
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws/workspaces?prefix=foo") as ws:
            ws.receive_text()


def test_lifespan_wires_workspaces_route_and_store(client):
    """정직검증 — 실제 ``lifespan``이 ``app.state.workspaces``를 부착하고
    workspaces 라우트가 등록되어 PUT/GET/DELETE 라운드트립한다. ``.cache/workspaces/``
    잔재가 남지 않도록 마지막 DELETE로 정리.
    """
    spec = {"nodes": [], "edges": []}
    name = "__lifespan_smoke__"

    r = client.put(
        f"/workspaces/claude/{name}",
        json={"spec": spec, "label": "lifespan smoke"},
    )
    assert r.status_code == 200

    r = client.get(f"/workspaces/claude/{name}")
    assert r.status_code == 200
    assert r.json()["label"] == "lifespan smoke"

    r = client.delete(f"/workspaces/claude/{name}")
    assert r.status_code == 204


# ── draft 서버 미러 (.scratch/ai-panel-conversations/02) ─────────────────────

def test_draft_put_then_get_round_trips(tmp_path):
    app = _app(tmp_path)
    c = TestClient(app)
    assert c.get("/draft").status_code == 404  # 미러 없음 — 아직 push 전

    spec = {"nodes": [{"id": "a", "type": "t", "params": {}}], "edges": []}
    r = c.put("/draft", json={"spec": spec})
    assert r.status_code == 200
    got = c.get("/draft")
    assert got.status_code == 200
    body = got.json()
    assert body["namespace"] == "draft" and body["name"] == "draft"
    assert body["spec"]["nodes"][0]["id"] == "a"


def test_draft_put_never_snapshots(tmp_path):
    """디바운스 자동저장 경로 — 스냅샷 회전을 오염시키지 않는다 (AI 쓰기만 스냅샷)."""

    app = _app(tmp_path)
    snaps = _stores(app).snapshots
    c = TestClient(app)
    spec = {"nodes": [], "edges": []}
    c.put("/draft", json={"spec": spec})
    c.put("/draft", json={"spec": spec})
    assert snaps.count("draft", "draft") == 0


def test_draft_put_tolerates_work_in_progress_graph(tmp_path):
    """스키마만 검증 — 미완성 그래프(미실존 타입·미연결)도 미러링된다."""
    app = _app(tmp_path)
    c = TestClient(app)
    spec = {"nodes": [{"id": "x", "type": "no_such_type_yet", "params": {}}],
            "edges": [{"source": "x", "target": "ghost"}]}
    assert c.put("/draft", json={"spec": spec}).status_code == 200
