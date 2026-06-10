"""ChatToolService — AI 패널 도구 6개 (ADR 0010)."""
import pytest

from swing_trader.nodes.pipeline import PipelineSpec


def _valid_spec_dict(svc) -> dict:
    """레지스트리에서 watchlist_source(ParamsBase — 필수 파라미터 없음)를 골라 최소 유효 spec을 만든다.

    custom_tickers_source 등은 필수 params가 있어 Pipeline 검증 실패 →
    Pipeline(parsed) 검증까지 호출하는 write_workspace에서 ValueError로 튕김.
    category 일치(source) + type이 'watchlist_source'인 것을 명시 선택.
    """
    catalog = svc.read_node_catalog()
    source = next(n for n in catalog if n.get("type") == "watchlist_source")
    return {"nodes": [{"id": "s1", "type": source["type"], "params": {}}], "edges": []}


def test_read_node_catalog_lists_registered_nodes(svc):
    catalog = svc.read_node_catalog()
    assert len(catalog) > 10  # 라이브러리가 등록돼 있다
    assert {"type", "category"} <= set(catalog[0].keys())


def test_list_and_read_workspace(svc):
    svc.workspaces.put("user", "w1", spec=PipelineSpec.model_validate(_valid_spec_dict(svc)))
    listed = svc.list_workspaces()
    assert any(m["namespace"] == "user" and m["name"] == "w1" for m in listed)
    ws = svc.read_workspace("user", "w1")
    assert ws["spec"]["nodes"][0]["id"] == "s1"


def test_read_workspace_missing_raises(svc):
    with pytest.raises(ValueError, match="찾을 수 없"):
        svc.read_workspace("user", "nope")


def test_read_workspace_invalid_namespace_raises(svc):
    with pytest.raises(ValueError, match="namespace"):
        svc.read_workspace("etc", "w1")


# ── Task 6: write_workspace ──────────────────────────────────────────────────

def test_write_workspace_creates_and_emits_action(svc):
    out = svc.write_workspace("claude", "idea1", _valid_spec_dict(svc), label="제안")
    assert out["created"] is True and out["snapshot_saved"] is False
    assert svc.workspaces.get("claude", "idea1") is not None
    assert svc._test_actions[-1]["kind"] == "workspace_written"
    assert svc._test_actions[-1]["created"] is True


def test_write_workspace_overwrite_snapshots_first(svc):
    svc.write_workspace("user", "mine", _valid_spec_dict(svc))
    out = svc.write_workspace("user", "mine", _valid_spec_dict(svc), label="수정판")
    assert out["created"] is False and out["snapshot_saved"] is True
    assert svc._snapshots.count("user", "mine") == 1


def test_write_workspace_rejects_invalid_spec(svc):
    bad = {"nodes": [{"id": "x", "type": "no_such_node_type", "params": {}}], "edges": []}
    with pytest.raises(ValueError, match="검증 실패"):
        svc.write_workspace("user", "bad", bad)
    assert svc.workspaces.get("user", "bad") is None  # 저장 안 됨


def test_write_workspace_rejects_bad_namespace_or_name(svc):
    with pytest.raises(ValueError):
        svc.write_workspace("etc", "x", _valid_spec_dict(svc))
    with pytest.raises(ValueError):
        svc.write_workspace("user", "bad name!", _valid_spec_dict(svc))


def test_tool_surface_is_exactly_six(svc):
    """가드 회귀(ADR 0010) — 도구 표면 고정. autotrade/settings 접근류가 늘면 깨진다."""
    from swing_trader.chat.tools import TOOL_NAMES
    public = {m for m in dir(svc) if not m.startswith("_") and callable(getattr(svc, m))
              and m != "workspaces"}
    assert public == set(TOOL_NAMES)


# ── Task 7: read_backtest_result + create_dev_issue ──────────────────────────

def test_read_backtest_result_returns_latest(svc):
    from swing_trader.nodes.pipeline import PipelineResult
    spec = PipelineSpec.model_validate({
        "nodes": [{"id": "bt", "type": "trade", "params": {"mode": "백테스트"}}],
        "edges": [],
    })
    row = {"ticker": "005930", "metrics": {"total_return": 0.11},
           "diagnostics": {"payoff": 1.2}}
    svc._run_history.record(spec, PipelineResult(node_results={"bt": [row]},
                                                 terminal_node_ids=["bt"]))
    out = svc.read_backtest_result()
    assert out["trade_summaries"][0]["metrics"]["total_return"] == 0.11


def test_read_backtest_result_empty_raises(svc):
    with pytest.raises(ValueError, match="실행 기록이 없"):
        svc.read_backtest_result()


def test_create_dev_issue_writes_markdown(svc):
    out = svc.create_dev_issue("RSI 점수 노드", "사용자 매매법에 RSI 기반 Score 노드 필요.\n파라미터: period.")
    p = svc._scratch_root / "ai-panel-backlog" / "issues"
    files = list(p.glob("01-*.md"))
    assert len(files) == 1 and out["path"].endswith(files[0].name)
    text = files[0].read_text(encoding="utf-8")
    assert "Status: needs-triage" in text and "RSI" in text
    assert svc._test_actions[-1]["kind"] == "issue_created"


def test_create_dev_issue_increments_number(svc):
    svc.create_dev_issue("A", "a")
    svc.create_dev_issue("B", "b")
    p = svc._scratch_root / "ai-panel-backlog" / "issues"
    assert len(list(p.glob("02-*.md"))) == 1
