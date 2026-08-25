"""NodeBuildRegistry — 승인 상태기계 + 단일 슬롯 + JSONL 이력 (스펙 §3.6)."""

import json

import pytest

from swing_trader.nodebuild.registry import NodeBuildRegistry


@pytest.fixture
def registry(tmp_path):
    return NodeBuildRegistry(history_path=tmp_path / "node_builds.jsonl")


def test_request_creates_pending_slot(registry):
    req = registry.request("뉴스 노드", "## 요구사항\n...")
    assert req["status"] == "pending_approval"
    assert req["build_id"]
    snap = registry.snapshot()
    assert snap["build_id"] == req["build_id"]
    assert snap["title"] == "뉴스 노드"
    assert snap["status"] == "pending_approval"


def test_second_request_rejected_while_slot_occupied(registry):
    registry.request("a", "b")
    with pytest.raises(ValueError):
        registry.request("c", "d")


def test_approve_then_stages_then_ready(registry, tmp_path):
    bid = registry.request("a", "b")["build_id"]
    approved = registry.approve(bid)
    assert approved["status"] == "building"
    registry.set_stage(bid, "testing")
    assert registry.snapshot()["stage"] == "testing"
    registry.finish(bid, status="ready", commit="abc123")
    snap = registry.snapshot()
    assert snap["status"] == "ready"
    assert snap["commit"] == "abc123"
    # JSONL 이력 — 종결 시에만 append
    lines = (tmp_path / "node_builds.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["build_id"] == bid
    assert rec["status"] == "ready"
    assert rec["commit"] == "abc123"


def test_reject_finalizes_and_records(registry, tmp_path):
    bid = registry.request("a", "b")["build_id"]
    rejected = registry.reject(bid)
    assert rejected["status"] == "rejected"
    rec = json.loads(
        (tmp_path / "node_builds.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert rec["status"] == "rejected"


def test_approve_unknown_or_wrong_state_raises(registry):
    with pytest.raises(ValueError):
        registry.approve("nope")
    bid = registry.request("a", "b")["build_id"]
    registry.approve(bid)
    with pytest.raises(ValueError):
        registry.approve(bid)  # 이미 building
    with pytest.raises(ValueError):
        registry.reject(bid)  # pending에서만 거절 가능


def test_finish_failed_with_issue_path(registry, tmp_path):
    bid = registry.request("a", "b")["build_id"]
    registry.approve(bid)
    registry.finish(
        bid, status="failed", error="게이트 실패", issue_path=".scratch/x/04-a.md"
    )
    snap = registry.snapshot()
    assert snap["status"] == "failed"
    assert snap["error"] == "게이트 실패"
    assert snap["issue_path"] == ".scratch/x/04-a.md"


def test_new_request_allowed_after_terminal(registry):
    bid = registry.request("a", "b")["build_id"]
    registry.approve(bid)
    registry.finish(bid, status="failed", error="x")
    req2 = registry.request("c", "d")
    assert req2["build_id"] != bid


def test_wait_until_finished(registry):
    bid = registry.request("a", "b")["build_id"]
    registry.approve(bid)
    assert registry.wait_until_finished(bid, timeout=0.05) is False
    registry.finish(bid, status="ready", commit="c")
    assert registry.wait_until_finished(bid, timeout=1.0) is True
    # 모르는 build_id는 기다릴 대상이 없다 — 즉시 True
    assert registry.wait_until_finished("nope", timeout=0.05) is True


def test_requirement_md_kept_in_snapshot(registry):
    registry.request("a", "## 상세")
    assert registry.snapshot()["requirement_md"] == "## 상세"
