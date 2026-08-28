"""RunHistory — 최근 실행 결과 ring buffer (AI 패널 read_backtest_result의 데이터원)."""
from datetime import date
from pathlib import Path

from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec
from swing_trader.run_history import RunHistory, RunRecord


def _spec_with_trade() -> PipelineSpec:
    return PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
            {"id": "bt", "type": "trade", "params": {"mode": "백테스트"}},
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2024-03-31",
    })


def _result() -> PipelineResult:
    trade_row = {
        "ticker": "005930",
        "return_pct": 0.05,
        "entry_date": date(2024, 1, 5),
        "metrics": {"total_return": 0.11, "win_rate": 0.51},
        "diagnostics": {"exit_reason_counts": {"take": 7, "stop": 6}},
        "equity_curve": [1.0, 1.02, 1.05],
        "capital_curve": [1_000_000, 1_020_000, 1_050_000],
        "daily_node_counts": [
            {"date": "2024-01-05", "items": [{"node_id": "src", "count": 3}]}
        ],
    }
    return PipelineResult(node_results={"src": [{"ticker": "005930"}], "bt": [trade_row]},
                          terminal_node_ids=["bt"])


def test_record_and_latest_extracts_trade_summary():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result())
    rec = h.latest(0)
    assert isinstance(rec, RunRecord)
    assert rec.trade_summaries[0]["node_id"] == "bt"
    assert rec.trade_summaries[0]["metrics"]["total_return"] == 0.11
    assert rec.trade_summaries[0]["diagnostics"]["exit_reason_counts"]["stop"] == 6
    assert rec.trade_summaries[0]["trade_count"] == 1
    # 거래 행에서 무거운 컬럼은 제거돼 있다
    trade0 = rec.trade_summaries[0]["trades"][0]
    assert "metrics" not in trade0
    assert "equity_curve" not in trade0
    assert "capital_curve" not in trade0
    # date 객체는 ISO 문자열로 정규화돼 있다
    assert trade0["entry_date"] == "2024-01-05"
    assert rec.reference_time == date(2024, 3, 31)
    assert rec.node_row_counts == {"src": 1, "bt": 1}


def test_latest_empty_and_out_of_range_returns_none():
    h = RunHistory(maxlen=5)
    assert h.latest(0) is None
    h.record(_spec_with_trade(), _result())
    assert h.latest(3) is None


def test_maxlen_evicts_oldest():
    h = RunHistory(maxlen=2)
    for _ in range(3):
        h.record(_spec_with_trade(), _result())
    assert h.latest(0) is not None and h.latest(1) is not None and h.latest(2) is None


def test_record_stores_full_trades_no_write_time_cap():
    """거래 절단은 read-time 투영(chat tools)으로 이동 — 저장은 전량.

    'LLM 컨텍스트 보호'라는 소비자 사정이 저장 스키마에 박혀 있던 것을 해소
    (.scratch/streamsets-ux/issues/03). 사용자 이력 UI는 전량을 본다.
    """
    h = RunHistory(maxlen=2)
    res = _result()
    res.node_results["bt"] = res.node_results["bt"] * 120
    h.record(_spec_with_trade(), res)
    s = h.latest(0).trade_summaries[0]
    assert s["trade_count"] == 120 and len(s["trades"]) == 120


def test_record_preserves_curves_in_summary():
    """equity/capital curve는 요약에 보존 — 과거 런 재열람 시 차트 복원용."""
    h = RunHistory(maxlen=2)
    h.record(_spec_with_trade(), _result())
    s = h.latest(0).trade_summaries[0]
    assert s["equity_curve"] == [1.0, 1.02, 1.05]
    assert s["capital_curve"] == [1_000_000, 1_020_000, 1_050_000]
    # 거래 행 안의 복제 컬럼 strip은 유지 (행마다 중복이라 정보 손실 없음)
    assert "equity_curve" not in s["trades"][0]


def test_record_lifts_daily_node_counts_to_summary():
    """일별 노드 카운트도 curves처럼 summary 보존 + 행에서는 strip —
    이력 모달 '노드 카운트' 탭 재열람 (.scratch/history-monitor-merge/issues/01)."""
    h = RunHistory(maxlen=2)
    h.record(_spec_with_trade(), _result())
    s = h.latest(0).trade_summaries[0]
    assert s["daily_node_counts"][0]["date"] == "2024-01-05"
    assert "daily_node_counts" not in s["trades"][0]


def test_record_daily_counts_override_covers_zero_trade_runs():
    """거래 0건 런은 trade 결과 행이 없어 행-lift가 유실 — API 계층이 이벤트로
    누적한 카운트를 override로 전달하면 그것을 쓴다 (라이브 버그 수정,
    .scratch/history-monitor-merge/issues/02 Comments).
    """
    h = RunHistory(maxlen=2)
    res = PipelineResult(
        node_results={"src": [{"ticker": "005930"}], "bt": []},  # 거래 0건
        terminal_node_ids=["bt"],
    )
    acc = {"bt": [{"date": "2024-01-05", "items": [{"node_id": "src", "count": 3}]}]}
    h.record(_spec_with_trade(), res, daily_node_counts=acc)
    s = h.latest(0).trade_summaries[0]
    assert s["trade_count"] == 0
    assert s["daily_node_counts"] == acc["bt"]


def test_record_daily_counts_row_lift_wins_over_override():
    """행에 카운트가 실려 있으면(정상 거래 런) 행-lift가 단일 진실 — override 무시."""
    h = RunHistory(maxlen=2)
    acc = {"bt": [{"date": "9999-01-01", "items": []}]}
    h.record(_spec_with_trade(), _result(), daily_node_counts=acc)
    s = h.latest(0).trade_summaries[0]
    assert s["daily_node_counts"][0]["date"] == "2024-01-05"  # 행에서 lift


def test_record_stores_spec_edges():
    """플로우 시각화용 — 스펙 스냅샷에 edges도 포함 (구 라인은 빈 리스트 관용).

    target_port 등 부가 필드는 dump 그대로 보존 (도메인 정보 — 프론트 렌더는
    source/target만 사용).
    """
    h = RunHistory(maxlen=2)
    h.record(_spec_with_trade(), _result())
    edges = h.latest(0).spec_edges
    assert len(edges) == 1
    assert edges[0]["source"] == "src" and edges[0]["target"] == "bt"


def test_record_stores_spec_snapshot():
    """'이 런이 어떤 정의에서 나왔나'에 항상 답 — 노드별 type·파라미터 스냅샷."""
    h = RunHistory(maxlen=2)
    h.record(_spec_with_trade(), _result())
    rec = h.latest(0)
    by_id = {n["id"]: n for n in rec.spec_nodes}
    assert by_id["src"]["type"] == "custom_tickers_source"
    assert by_id["src"]["params"]["tickers"] == ["005930"]
    assert by_id["bt"]["params"]["mode"] == "백테스트"


def test_old_schema_line_loads_with_default_spec_nodes(tmp_path: Path):
    """구 스키마 JSONL 라인(spec_nodes 없음)도 기동 실패 없이 로드된다."""
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/old")
    # spec_nodes 키를 제거해 구 스키마 라인으로 변조
    import json as _json

    lines = p.read_text(encoding="utf-8").strip().splitlines()
    d = _json.loads(lines[-1])
    d.pop("spec_nodes", None)
    d.pop("spec_edges", None)
    p.write_text(_json.dumps(d, ensure_ascii=False) + "\n", encoding="utf-8")

    h2 = RunHistory(maxlen=5, path=p)
    rec = h2.latest(0)
    assert rec is not None and rec.workspace == "user/old"
    assert rec.spec_nodes == []
    assert rec.spec_edges == []


def test_list_for_returns_newest_first_filtered():
    """실행 이력 UI의 목록 데이터원 — 캔버스 키 필터 + 최신순."""
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    h.record(_spec_with_trade(), _result(), workspace="draft")
    h.record(_spec_with_trade(), _result(), workspace="user/a")

    recs = h.list_for("user/a")
    assert len(recs) == 2
    assert all(r.workspace == "user/a" for r in recs)
    assert recs[0].at >= recs[1].at  # 최신순
    assert h.list_for("user/none") == []


def test_record_with_origin_appears_in_origin_canvas_list():
    """AI 대리 실행(ai/*) 런은 실행을 요청한 대화 캔버스의 목록에도 나타난다.

    캔버스 스코프화가 만든 UX 맹점(이슈 ai-panel-backlog/09): AI가 ai/exp-1에서
    돌린 런을 draft 대화에서 시켰다면, 사용자는 draft 실험 목록에서 그 결과를
    찾을 수 있어야 한다. ai/ 캔버스 자신의 목록에서도 그대로 보인다.
    """
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="ai/exp-1", origin="draft")
    h.record(_spec_with_trade(), _result(), workspace="draft")

    recs = h.list_for("draft")
    assert len(recs) == 2  # 자기 런 + 대리 실행 런, 최신순
    assert recs[0].workspace == "draft"
    assert recs[1].workspace == "ai/exp-1" and recs[1].origin == "draft"
    assert len(h.list_for("ai/exp-1")) == 1
    # 무관한 캔버스에는 새지 않는다
    assert h.list_for("user/other") == []


def test_latest_for_includes_origin_matched_run():
    """read_backtest_result의 '현재 캔버스 최신 런' 경로도 대리 실행을 본다 —
    draft 대화에서 시킨 ai/ 런이 끝난 직후 "결과 어때?"가 바로 답해진다."""
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="ai/exp-1", origin="draft")
    rec = h.latest_for("draft", 0)
    assert rec is not None and rec.workspace == "ai/exp-1"


def test_origin_survives_persistence_and_legacy_lines_default_none(tmp_path: Path):
    """origin은 JSONL 왕복에서 보존되고, 필드가 없던 구 라인은 None으로 로드된다."""
    import json as _json

    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="ai/exp-1", origin="draft")
    h2 = RunHistory(maxlen=5, path=p)
    assert h2.latest(0).origin == "draft"
    assert len(h2.list_for("draft")) == 1  # 재시작 후에도 편입 유지

    d = _json.loads(p.read_text(encoding="utf-8").strip().splitlines()[-1])
    d.pop("origin", None)
    p.write_text(_json.dumps(d, ensure_ascii=False) + "\n", encoding="utf-8")
    assert RunHistory(maxlen=5, path=p).latest(0).origin is None


def test_experiment_counter_counts_by_target_workspace_not_origin():
    """순번·in-sample 반복은 실행된 캔버스의 사실 — 대리 실행이 원 캔버스의
    카운터를 밀지 않고, ai/ 캔버스는 자기 순번을 갖는다."""
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="draft")
    h.record(_spec_with_trade(), _result(), workspace="ai/exp-1", origin="draft")
    h.record(_spec_with_trade(), _result(), workspace="draft")

    draft_runs = [r for r in h.list_for("draft") if r.workspace == "draft"]
    assert [r.experiment_index for r in draft_runs] == [2, 1]  # 최신순
    ai_run = h.list_for("ai/exp-1")[0]
    assert ai_run.experiment_index == 1


def test_record_binds_workspace_and_run_id():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    rec = h.latest(0)
    assert rec.workspace == "user/gc"
    assert rec.run_id  # 비어있지 않음


def test_latest_for_returns_only_matching_workspace():
    h = RunHistory(maxlen=5)
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    h.record(_spec_with_trade(), _result(), workspace="draft")
    assert h.latest_for("user/a", 0).workspace == "user/a"
    assert h.latest_for("draft", 0).workspace == "draft"
    assert h.latest_for("user/none", 0) is None
    # 전역 latest는 가장 최근(draft)
    assert h.latest(0).workspace == "draft"


def test_persistence_roundtrip(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    # 새 인스턴스가 디스크에서 복원
    h2 = RunHistory(maxlen=5, path=p)
    rec = h2.latest(0)
    assert rec is not None and rec.workspace == "user/gc"
    assert rec.trade_summaries[0]["trade_count"] == 1
    assert rec.reference_time == date(2024, 3, 31)


def test_persistence_compacts_to_maxlen(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=2, path=p)
    for i in range(4):
        h.record(_spec_with_trade(), _result(), workspace=f"user/w{i}")
    h2 = RunHistory(maxlen=2, path=p)
    assert h2.latest(0).workspace == "user/w3"
    assert h2.latest(1).workspace == "user/w2"
    assert h2.latest(2) is None
    # 로드 시 tail compact — 파일 라인 수 ≤ maxlen
    assert len(p.read_text(encoding="utf-8").strip().splitlines()) <= 2


def test_persistence_skips_corrupt_lines(tmp_path: Path):
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")
    p.write_text("BROKEN{{{\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    h2 = RunHistory(maxlen=5, path=p)
    assert h2.latest(0) is not None and h2.latest(1) is None


def test_record_survives_persist_failure(tmp_path: Path, monkeypatch):
    """디스크 기록이 실패해도 record는 in-memory로 성공한다 (응답 비치명)."""
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(type(p), "open", boom)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")  # no raise
    assert h.latest(0).workspace == "user/gc"


def test_record_survives_serialization_failure(tmp_path: Path):
    """JSON 직렬화 불가 페이로드도 record는 in-memory로 성공한다."""
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    res = _result()
    res.node_results["bt"][0]["metrics"] = {"x": object()}  # json.dumps TypeError 유발
    h.record(_spec_with_trade(), res, workspace="user/gc")  # no raise
    assert h.latest(0).workspace == "user/gc"


def test_load_compact_rewrite_failure_keeps_loaded_records(
    tmp_path: Path, monkeypatch
):
    """compact rewrite 실패는 '이번에 못 줄임'일 뿐 — 로드된 레코드는 유지, 기동 비차단."""
    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/gc")

    def boom(*a, **k):
        raise OSError("read-only fs")

    monkeypatch.setattr(type(p), "replace", boom)
    h2 = RunHistory(maxlen=5, path=p)  # no raise
    assert h2.latest(0) is not None
    assert h2.latest(0).workspace == "user/gc"


# ─────────────────────────────────────────────────────────────────────
# 실험 카운터 — "이 캔버스에서 몇 번째 백테스트인가"
# (.scratch/product-benchmark/issues/06 C)
# ─────────────────────────────────────────────────────────────────────


def _spec_period(start: str, end: str) -> PipelineSpec:
    return PipelineSpec.model_validate({
        "nodes": [
            {
                "id": "bt",
                "type": "trade",
                "params": {"mode": "백테스트", "start_date": start, "end_date": end},
            }
        ],
        "edges": [],
        "reference_time": "2024-03-31",
    })


def test_backtest_period_reads_first_trade_node_dates():
    from swing_trader.run_history import backtest_period

    spec = _spec_period("2023-01-02", "2024-12-30")
    nodes = spec.model_dump(mode="json")["nodes"]
    assert backtest_period(nodes) == ("2023-01-02", "2024-12-30")
    # 백테스트 기간이 없는 스펙(라이브 모드·구 기록)은 정직하게 비운다
    assert backtest_period([{"id": "bt", "type": "trade", "params": {}}]) == (None, None)
    assert backtest_period([]) == (None, None)


def test_experiment_index_counts_per_canvas():
    """카운터는 캔버스 키별 — 다른 캔버스의 런이 번호를 밀지 않는다."""
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    h.record(_spec_with_trade(), _result(), workspace="draft")
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    assert h.latest_for("user/a").experiment_index == 2
    assert h.latest_for("draft").experiment_index == 1


def test_experiment_index_survives_eviction():
    """ring buffer가 옛 런을 밀어내도 번호는 되돌아가지 않는다 —
    직전 런이 자기 번호를 들고 있으므로 거기서 이어 센다."""
    h = RunHistory(maxlen=2)
    for _ in range(4):
        h.record(_spec_with_trade(), _result(), workspace="user/a")
    assert h.latest_for("user/a").experiment_index == 4


def test_in_sample_repeat_counts_consecutive_same_period_runs():
    """같은 구간을 반복해 돌리면 몇 회째인지 — OOS 미검증 경고의 근거."""
    h = RunHistory(maxlen=10)
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 2
    # 구간을 바꾸면 리셋 (= OOS로 나갔다)
    h.record(_spec_period("2022-01-03", "2022-12-29"), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1


def test_in_sample_repeat_ignores_other_canvas_runs():
    h = RunHistory(maxlen=10)
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    h.record(_spec_period("2019-01-02", "2019-12-30"), _result(), workspace="draft")
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 2


def test_period_unknown_runs_never_count_as_in_sample_repeat():
    """기간을 모르는 런(라이브·구 스펙)끼리는 '같은 구간'이라 할 수 없다."""
    h = RunHistory(maxlen=10)
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    h.record(_spec_with_trade(), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1


def test_record_stamps_experiment_onto_result_metrics():
    """순번은 이력에 기록되는 순간 확정되는 사실 — 그 런의 metrics에 함께 남긴다.

    결과 패널이 이력을 다시 조회하지 않고도 「N번째 백테스트」를 말할 수 있는
    유일한 경로 (기록자 = run_history가 유일한 소유자).
    """
    h = RunHistory(maxlen=10)
    res = _result()
    res.node_results["bt"] = [dict(res.node_results["bt"][0]) for _ in range(3)]
    h.record(_spec_period("2023-01-02", "2024-12-30"), res, workspace="user/a")

    for row in res.node_results["bt"]:  # 행마다 metrics가 따로라 전 행에 찍는다
        exp = row["metrics"]["experiment"]
        assert exp["index"] == 1
        assert exp["in_sample_repeat"] == 1
        assert exp["period_start"] == "2023-01-02"
        assert exp["period_end"] == "2024-12-30"
    # 저장된 요약에도 같은 값이 실려 이력 재열람에서 같은 배지가 뜬다
    assert h.latest(0).trade_summaries[0]["metrics"]["experiment"]["index"] == 1


def test_experiment_fields_default_on_legacy_json_lines(tmp_path: Path):
    """구 스키마 라인(카운터 필드 없음)도 기동 실패 없이 로드된다."""
    import json as _json

    p = tmp_path / "run_history.jsonl"
    h = RunHistory(maxlen=5, path=p)
    h.record(_spec_with_trade(), _result(), workspace="user/old")
    d = _json.loads(p.read_text(encoding="utf-8").strip().splitlines()[-1])
    d.pop("experiment_index", None)
    d.pop("in_sample_repeat", None)
    p.write_text(_json.dumps(d, ensure_ascii=False) + "\n", encoding="utf-8")

    rec = RunHistory(maxlen=5, path=p).latest(0)
    assert rec is not None and rec.experiment_index == 0 and rec.in_sample_repeat == 0


# ─────────────────────────────────────────────────────────────────────
# in-sample 반복은 "같은 기간 + 같은 스펙"일 때만
# (라운드 4 통합 리뷰 비차단 #2 — 우회 A/B가 경고를 자동 유발하던 문제)
# ─────────────────────────────────────────────────────────────────────


def _spec_ab(
    start: str = "2023-01-02",
    end: str = "2024-12-30",
    *,
    disabled: bool = False,
    stop_loss: float = 0.05,
    edge_target: str = "bt",
) -> PipelineSpec:
    return PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["A"]}},
            {
                "id": "f1",
                "type": "market_trend_filter",
                "params": {"ma_days": 20},
                "disabled": disabled,
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": start,
                    "end_date": end,
                    "stop_loss_pct": stop_loss,
                },
            },
        ],
        "edges": [
            {"source": "src", "target": "f1"},
            {"source": "f1", "target": edge_target},
        ],
        "reference_time": "2024-03-31",
    })


def test_bypass_ab_does_not_count_as_in_sample_repeat():
    """우회 토글 A/B(기간 동일·노드 하나만 off)는 반복이 아니다.

    이슈 07의 본래 용도가 '정확히 한 비트만 다른 A/B'인데 그걸 하는 순간
    「OOS 미검증」 경고가 뜨면 두 기능이 서로를 방해한다.
    """
    h = RunHistory(maxlen=10)
    h.record(_spec_ab(), _result(), workspace="user/a")
    h.record(_spec_ab(disabled=True), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1


def test_param_change_does_not_count_as_in_sample_repeat():
    """손절 3 vs 5 같은 파라미터 탐색도 '다른 실험' — 같은 기간이어도 반복 아님."""
    h = RunHistory(maxlen=10)
    h.record(_spec_ab(stop_loss=0.03), _result(), workspace="user/a")
    h.record(_spec_ab(stop_loss=0.05), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1


def test_edge_rewire_does_not_count_as_in_sample_repeat():
    h = RunHistory(maxlen=10)
    h.record(_spec_ab(), _result(), workspace="user/a")
    h.record(_spec_ab(edge_target="src"), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1


def test_identical_spec_and_period_still_counts_as_repeat():
    """아무것도 바꾸지 않고 다시 돌린 경우 = 진짜 in-sample 반복."""
    h = RunHistory(maxlen=10)
    h.record(_spec_ab(), _result(), workspace="user/a")
    h.record(_spec_ab(), _result(), workspace="user/a")
    h.record(_spec_ab(), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 3


def test_spec_fingerprint_ignores_node_and_edge_ordering():
    """의미 없는 차이(순서)로 '다른 스펙'이 되면 경고가 반대로 죽는다."""
    from swing_trader.run_history import spec_fingerprint

    a = _spec_ab().model_dump(mode="json")
    reordered_nodes = list(reversed(a["nodes"]))
    reordered_edges = list(reversed(a["edges"]))
    assert spec_fingerprint(a["nodes"], a["edges"]) == spec_fingerprint(
        reordered_nodes, reordered_edges
    )
    # 파라미터 키 순서도 무의미한 차이
    shuffled = [
        {**n, "params": dict(reversed(list((n.get("params") or {}).items())))}
        for n in a["nodes"]
    ]
    assert spec_fingerprint(a["nodes"], a["edges"]) == spec_fingerprint(
        shuffled, a["edges"]
    )


def test_spec_fingerprint_separates_bypass_and_role_port():
    """우회 플래그와 역할 포트는 전략이 달라지는 차이 — 지문이 갈려야 한다."""
    from swing_trader.run_history import spec_fingerprint

    a = _spec_ab().model_dump(mode="json")
    b = _spec_ab(disabled=True).model_dump(mode="json")
    assert spec_fingerprint(a["nodes"], a["edges"]) != spec_fingerprint(
        b["nodes"], b["edges"]
    )
    ported = [{**e, "target_port": "청산"} for e in a["edges"]]
    assert spec_fingerprint(a["nodes"], a["edges"]) != spec_fingerprint(
        a["nodes"], ported
    )


def test_snapshotless_old_records_never_count_as_repeat():
    """스펙 스냅샷이 없던 시절 기록과는 '같은 스펙'을 주장할 수 없다."""
    h = RunHistory(maxlen=10)
    rec = h.record(_spec_ab(), _result(), workspace="user/a")
    rec.spec_nodes, rec.spec_edges = [], []  # 구 기록 재현
    h.record(_spec_ab(), _result(), workspace="user/a")
    assert h.latest_for("user/a").in_sample_repeat == 1
