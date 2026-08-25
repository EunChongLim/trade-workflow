"""ChatToolService — AI 패널 도구 11개 (ADR 0010, Task C1)."""
import pathlib

import pytest

from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec


def _valid_spec_dict(svc) -> dict:
    """레지스트리에서 watchlist_source(ParamsBase — 필수 파라미터 없음)를 골라 최소 유효 spec을 만든다."""
    catalog = svc.read_node_catalog()
    source = next(n for n in catalog if n.get("type") == "watchlist_source")
    return {"nodes": [{"id": "s1", "type": source["type"], "params": {}}], "edges": []}


def test_read_node_catalog_lists_registered_nodes(svc):
    catalog = svc.read_node_catalog()
    assert len(catalog) > 10  # 라이브러리가 등록돼 있다
    assert {"type", "category"} <= set(catalog[0].keys())


def test_list_and_read_workspace(svc):
    svc._workspaces.put("user", "w1", spec=PipelineSpec.model_validate(_valid_spec_dict(svc)))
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
    assert svc._workspaces.get("claude", "idea1") is not None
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
    assert svc._workspaces.get("user", "bad") is None  # 저장 안 됨


def test_write_workspace_rejects_bad_namespace_or_name(svc):
    with pytest.raises(ValueError):
        svc.write_workspace("etc", "x", _valid_spec_dict(svc))
    with pytest.raises(ValueError):
        svc.write_workspace("user", "bad name!", _valid_spec_dict(svc))


# ── draft 미러: AI가 draft 캔버스를 읽고 쓴다 (.scratch/ai-panel-conversations/02) ──

def test_read_and_write_draft_workspace(svc):
    out = svc.write_workspace("draft", "draft", _valid_spec_dict(svc))
    assert out["created"] is True and out["namespace"] == "draft"
    ws = svc.read_workspace("draft", "draft")
    assert ws["spec"]["nodes"][0]["id"] == "s1"
    assert any(m["namespace"] == "draft" for m in svc.list_workspaces())
    assert svc._test_actions[-1]["kind"] == "workspace_written"


def test_write_draft_overwrite_snapshots_first(svc):
    """AI의 draft 덮어쓰기도 되돌리기 대상 — 쓰기 전 스냅샷."""
    svc.write_workspace("draft", "draft", _valid_spec_dict(svc))
    out = svc.write_workspace("draft", "draft", _valid_spec_dict(svc))
    assert out["created"] is False and out["snapshot_saved"] is True
    assert svc._snapshots.count("draft", "draft") == 1


def test_draft_namespace_requires_fixed_name(svc):
    """draft는 단일 슬롯 — name은 'draft'만 (임의 이름으로 슬롯 증식 방지)."""
    with pytest.raises(ValueError):
        svc.read_workspace("draft", "other")
    with pytest.raises(ValueError):
        svc.write_workspace("draft", "other", _valid_spec_dict(svc))


def test_tool_surface_is_exactly_twelve(svc):
    """도구 표면 고정 — autotrade·settings가 실수로 섞여 드는 것을 막는 가드.

    개수가 늘어도 성격은 같다: 이 목록에 없는 것은 AI가 만질 수 없다.
    Task C1이 read_run_status를 더하며 10 → 11개, 노드 빌드(ADR 0015)의
    request_node_build가 12개째 — 단 이 도구는 승인 카드 생성까지다(잡 기동은
    owner 전용 REST).
    """
    from swing_trader.chat.tools import TOOL_NAMES
    assert set(TOOL_NAMES) == {
        "read_node_catalog",
        "list_workspaces",
        "read_workspace",
        "write_workspace",
        "read_backtest_result",
        "create_dev_issue",
        "run_backtest",
        "read_run_status",
        "list_runs",
        "compare_runs",
        "read_verified_findings",
        "request_node_build",
    }
    assert not any("autotrade" in n or "setting" in n for n in TOOL_NAMES)
    # dir() 절반이 진짜 가드다 — TOOL_NAMES만 보면 누가 read_settings(self) 같은
    # public 메서드를 추가하고 TOOL_NAMES에 올리는 걸 깜빡해도 이 assert는 그냥
    # 통과한다. dir(svc)와 맞대야 "TOOL_NAMES에 없는 public 메서드가 생겼다"는
    # 사고(ADR 0010이 막으려는 바로 그 실수)를 잡는다.
    # set_cancel_event·set_progress_callback은 Task C1에서 제거됐다 —
    # run_backtest가 배경 스레드로 넘어가며 턴 스코프 취소·진행 콜백을
    # 더는 안 받는다(배경 실행의 취소·진행은 ActiveRunRegistry가 대신한다).
    public = {m for m in dir(svc) if not m.startswith("_")}
    assert public == set(TOOL_NAMES) | {
        "set_current_workspace",
    }


# ── Task 7: read_backtest_result + create_dev_issue ──────────────────────────

def test_read_backtest_result_returns_latest(svc):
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
    # 캔버스 스코프화 포맷 — workspace(미기록=None)·run_id·at 동봉
    assert out["workspace"] is None
    assert out["run_id"] and out["at"]


def test_read_backtest_result_empty_raises(svc):
    with pytest.raises(ValueError, match="실행 기록이 없"):
        svc.read_backtest_result()


def test_read_backtest_result_caps_trades_and_strips_curves(svc):
    """LLM 컨텍스트 보호는 read-time 투영 — 저장은 전량, 응답만 50건 절단+curve 제거.

    ADR 0010 컨텍스트 보호 정책의 회귀 테스트 (저장 시점에서 이동,
    .scratch/streamsets-ux/issues/03).
    """
    spec = PipelineSpec.model_validate({
        "nodes": [{"id": "bt", "type": "trade", "params": {"mode": "백테스트"}}],
        "edges": [],
    })
    row = {"ticker": "005930", "metrics": {"total_return": 0.11},
           "diagnostics": {"payoff": 1.2},
           "equity_curve": [1.0, 1.02], "capital_curve": [100, 102],
           "daily_node_counts": [{"date": "2024-01-05", "items": []}]}
    svc._run_history.record(
        spec,
        PipelineResult(node_results={"bt": [row] * 120}, terminal_node_ids=["bt"]),
    )
    out = svc.read_backtest_result()
    s = out["trade_summaries"][0]
    assert s["trade_count"] == 120
    assert len(s["trades"]) == 50  # 응답 절단 — 전량은 이력 API가 담당
    assert s["trades_truncated"] == 70
    assert "equity_curve" not in s and "capital_curve" not in s
    assert "daily_node_counts" not in s  # 일별 로그도 LLM 응답에서 제외


# ── 캔버스 스코프화: read_backtest_result 캔버스 바인딩 + fallback ───────────

def _record_run(svc, workspace):
    spec = PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
            {"id": "bt", "type": "trade", "params": {"mode": "백테스트"}},
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2024-03-31",
    })
    result = PipelineResult(
        node_results={"bt": [{"ticker": "005930", "return_pct": 0.05,
                              "metrics": {"total_return": 0.11}}]},
        terminal_node_ids=["bt"],
    )
    svc._run_history.record(spec, result, workspace=workspace)


def test_read_backtest_defaults_to_current_workspace(svc):
    _record_run(svc, "user/a")
    _record_run(svc, "draft")  # 전역 최신은 draft
    svc.set_current_workspace("user/a")
    out = svc.read_backtest_result()
    assert out["workspace"] == "user/a"
    assert out["run_id"]
    # 읽음 액션 발행 (스펙 §1 투명화)
    kinds = [a["kind"] for a in svc._test_actions]
    assert "backtest_result_read" in kinds


def test_read_backtest_explicit_workspace_overrides(svc):
    _record_run(svc, "user/a")
    _record_run(svc, "draft")
    svc.set_current_workspace("user/a")
    assert svc.read_backtest_result(workspace="draft")["workspace"] == "draft"


def test_read_backtest_no_run_for_workspace_returns_fallback(svc):
    _record_run(svc, "draft")
    svc.set_current_workspace("user/none")
    out = svc.read_backtest_result()
    assert out["no_run_for_workspace"] == "user/none"
    assert out["global_latest"]["workspace"] == "draft"
    # fallback은 에러가 아니고, 읽음 액션도 발행하지 않는다
    assert all(a["kind"] != "backtest_result_read" for a in svc._test_actions)


def test_read_backtest_no_runs_at_all_raises(svc):
    svc.set_current_workspace("user/a")
    with pytest.raises(ValueError):
        svc.read_backtest_result()


def test_read_backtest_without_context_uses_global_latest(svc):
    _record_run(svc, "user/a")
    out = svc.read_backtest_result()  # set_current_workspace 미호출
    assert out["workspace"] == "user/a"


def test_read_backtest_fallback_echoes_run_index(svc):
    """run_index 초과 fallback이 '기록 자체가 없다'로 오독되지 않게 run_index를 에코한다."""
    _record_run(svc, "user/a")
    _record_run(svc, "draft")
    svc.set_current_workspace("user/a")
    out = svc.read_backtest_result(run_index=1)  # user/a에는 1개뿐
    assert out["no_run_for_workspace"] == "user/a"
    assert out["run_index"] == 1
    assert "run_index=1" in out["hint"]


def test_read_backtest_fallback_hint_for_unknown_workspace_run(svc):
    """전역 최신이 캔버스 미상(workspace=None) 런이면 hint가 조회 불가를 안내한다."""
    _record_run(svc, None)  # 외부/구버전 실행 — 캔버스 미상
    svc.set_current_workspace("user/none")
    out = svc.read_backtest_result()
    assert out["global_latest"]["workspace"] is None
    assert "조회할 수 없다" in out["hint"]


def test_read_backtest_rejects_invalid_workspace_argument(svc):
    with pytest.raises(ValueError):
        svc.read_backtest_result(workspace="etc/x")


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


def test_create_dev_issue_numbers_past_99(svc):
    """채번이 자릿수에 걸리면 안 된다 (감사 우려 4).

    두 자리 glob으로 세던 이전 구현은 100번대 파일을 못 봐서 99 다음부터
    계속 100을 재발급했다 — 실측 `98, 99, 100, 100, 100, …`.
    """
    issues = svc._scratch_root / "ai-panel-backlog" / "issues"
    issues.mkdir(parents=True, exist_ok=True)
    for n in range(1, 100):  # 01~99 선점
        (issues / f"{n:02d}-old.md").write_text("x", encoding="utf-8")

    numbers = []
    for i in range(5):
        out = svc.create_dev_issue(f"신규 {i}", "본문")
        numbers.append(int(pathlib.Path(out["path"]).name.split("-")[0]))
    assert numbers == [100, 101, 102, 103, 104]


def test_create_dev_issue_never_overwrites_an_existing_file(svc):
    """같은 제목이 두 번 와도 앞 파일을 조용히 덮지 않는다."""
    issues = svc._scratch_root / "ai-panel-backlog" / "issues"
    issues.mkdir(parents=True, exist_ok=True)
    # 채번이 다음으로 지목할 자리를 같은 슬러그로 미리 점유
    (issues / "01-같은-제목.md").write_text("먼저 있던 내용", encoding="utf-8")

    out = svc.create_dev_issue("같은 제목", "새 본문")
    assert (issues / "01-같은-제목.md").read_text(encoding="utf-8") == "먼저 있던 내용"
    assert pathlib.Path(out["path"]).name == "02-같은-제목.md"
    assert "새 본문" in pathlib.Path(out["path"]).read_text(encoding="utf-8")
