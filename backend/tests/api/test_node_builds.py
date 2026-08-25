"""노드 빌드 REST — approve·reject·active + 재시작 (스펙 §3.4, owner 전용)."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from swing_trader.api.node_builds import router as node_builds_router
from swing_trader.nodebuild.registry import NodeBuildRegistry

from ..conftest import scoped_app

_WAIT = 5.0


def _app(tmp_path):
    app, stores = scoped_app(node_builds_router, root=tmp_path)
    app.state.node_builds = NodeBuildRegistry(history_path=tmp_path / "builds.jsonl")
    started: list[str] = []
    app.state.node_build_starter = started.append  # build_id를 기록하는 fake
    return app, app.state.node_builds, started


def test_get_active_is_empty_shape(tmp_path):
    app, _reg, _started = _app(tmp_path)
    r = TestClient(app).get("/node-builds/active")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] is None
    assert set(body) >= {"build_id", "title", "status", "stage", "error", "commit"}


def test_approve_starts_job(tmp_path):
    app, reg, started = _app(tmp_path)
    bid = reg.request("뉴스 노드", "req")["build_id"]
    c = TestClient(app)
    r = c.post(f"/node-builds/{bid}/approve")
    assert r.status_code == 200
    assert r.json()["status"] == "building"
    assert started == [bid]
    assert c.get("/node-builds/active").json()["status"] == "building"


def test_approve_unknown_404(tmp_path):
    app, _reg, _started = _app(tmp_path)
    assert TestClient(app).post("/node-builds/nope/approve").status_code == 404


def test_reject_then_approve_409(tmp_path):
    app, reg, started = _app(tmp_path)
    bid = reg.request("a", "b")["build_id"]
    c = TestClient(app)
    assert c.post(f"/node-builds/{bid}/reject").status_code == 200
    assert reg.snapshot()["status"] == "rejected"
    assert c.post(f"/node-builds/{bid}/approve").status_code == 409
    assert started == []


def test_member_forbidden(tmp_path, as_member):
    app, reg, _started = _app(tmp_path)
    bid = reg.request("a", "b")["build_id"]
    c = as_member(TestClient(app))
    assert c.get("/node-builds/active").status_code == 403
    assert c.post(f"/node-builds/{bid}/approve").status_code == 403


def test_unwired_registry_503(tmp_path):
    app, _stores = scoped_app(node_builds_router, root=tmp_path)
    assert TestClient(app).get("/node-builds/active").status_code == 503


def test_restart_calls_restarter(tmp_path):
    app, _reg, _started = _app(tmp_path)
    called = threading.Event()
    app.state.restarter = called.set
    r = TestClient(app).post("/system/restart")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "auto_reload" in body
    assert called.wait(timeout=_WAIT), "재시작 콜백이 호출되지 않았다"


def test_restart_member_forbidden(tmp_path, as_member):
    app, _reg, _started = _app(tmp_path)
    app.state.restarter = lambda: None
    assert as_member(TestClient(app)).post("/system/restart").status_code == 403
