"""실행 이력 REST — 이력을 AI 전용에서 사용자 1급 객체로 승격 (.scratch/streamsets-ux/issues/03).

workspaces API와 동일하게 작은 fake app으로 라우터 격리 검증.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from swing_trader.api.run_history import router as run_history_router
from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec
from swing_trader.run_history import RunHistory


def _spec() -> PipelineSpec:
    return PipelineSpec.model_validate({
        "nodes": [{"id": "bt", "type": "trade", "params": {"mode": "백테스트"}}],
        "edges": [],
        "reference_time": "2024-03-31",
    })


def _result(total_return: float = 0.11) -> PipelineResult:
    row = {
        "ticker": "005930",
        "metrics": {
            "total_return": total_return,
            "max_drawdown": -0.09,
            "win_rate": 0.51,
            "trade_count": 12,
            "cagr": 0.21,
            "sharpe_ratio": 1.3,
            "excess_cagr": 0.07,
            "metrics_version": 2,
        },
        "diagnostics": {"payoff": 1.2},
        "equity_curve": [{"date": "2024-01-02", "equity": 1.0, "drawdown": 0.0}],
        "daily_node_counts": [
            {"date": "2024-01-02", "items": [{"node_id": "bt", "count": 1}]}
        ],
    }
    return PipelineResult(node_results={"bt": [row]}, terminal_node_ids=["bt"])


def _app():
    app = FastAPI()
    app.include_router(run_history_router)
    app.state.run_history = RunHistory(maxlen=10)
    return app


def test_list_returns_summaries_newest_first():
    app = _app()
    h: RunHistory = app.state.run_history
    h.record(_spec(), _result(0.05), workspace="user/a")
    h.record(_spec(), _result(0.11), workspace="user/a")
    h.record(_spec(), _result(0.99), workspace="draft")
    c = TestClient(app)

    r = c.get("/run-history", params={"workspace": "user/a"})

    assert r.status_code == 200
    items = r.json()
    assert len(items) == 2
    assert items[0]["summary"]["total_return"] == 0.11  # 최신 먼저
    assert items[1]["summary"]["total_return"] == 0.05
    for it in items:
        assert it["run_id"] and it["at"]
        assert it["reference_time"] == "2024-03-31"
        # 목록은 요약만 — 무거운 페이로드 없음
        assert "trade_summaries" not in it


def test_list_summary_exposes_v2_metric_keys():
    """목록 요약은 신규(정직) 지표 기준 — 구버전 판별용 metrics_version 포함."""
    app = _app()
    h: RunHistory = app.state.run_history
    h.record(_spec(), _result(), workspace="user/a")
    c = TestClient(app)

    s = c.get("/run-history", params={"workspace": "user/a"}).json()[0]["summary"]

    assert s["cagr"] == 0.21
    assert s["sharpe_ratio"] == 1.3
    assert s["excess_cagr"] == 0.07
    assert s["metrics_version"] == 2


def test_list_summary_marks_legacy_runs_with_missing_version():
    """v1 기록엔 metrics_version이 없다 — 프론트가 '구버전 지표' 배지를 다는 근거."""
    app = _app()
    h: RunHistory = app.state.run_history
    legacy = PipelineResult(
        node_results={
            "bt": [{"ticker": "005930", "metrics": {"total_return": 0.3}}]
        },
        terminal_node_ids=["bt"],
    )
    h.record(_spec(), legacy, workspace="user/a")
    c = TestClient(app)

    s = c.get("/run-history", params={"workspace": "user/a"}).json()[0]["summary"]

    assert s["total_return"] == 0.3
    assert s["metrics_version"] is None
    assert s["cagr"] is None


def test_list_empty_workspace_returns_empty_list():
    c = TestClient(_app())
    r = c.get("/run-history", params={"workspace": "user/none"})
    assert r.status_code == 200
    assert r.json() == []


def test_detail_returns_full_record():
    app = _app()
    h: RunHistory = app.state.run_history
    rec = h.record(_spec(), _result(), workspace="user/a")
    c = TestClient(app)

    r = c.get(f"/run-history/{rec.run_id}")

    assert r.status_code == 200
    body = r.json()
    assert body["run_id"] == rec.run_id
    s = body["trade_summaries"][0]
    assert s["metrics"]["total_return"] == 0.11
    assert s["equity_curve"][0]["equity"] == 1.0
    assert body["spec_nodes"][0]["type"] == "trade"
    assert body["spec_edges"] == []  # 이 스펙은 엣지 없음 — 필드 존재가 계약
    assert s["daily_node_counts"][0]["items"][0]["count"] == 1


def test_detail_missing_returns_404():
    c = TestClient(_app())
    assert c.get("/run-history/nope").status_code == 404


# ─────────────────────────────────────────────────────────────────────
# 백테스트 기간 컬럼 + 실험 카운터 (.scratch/product-benchmark/issues/06 C)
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


def test_list_item_carries_backtest_period():
    """기간이 다른 런이 나란히 놓여도 구분되게 — 목록에 start~end (이슈 08 의존)."""
    app = _app()
    h: RunHistory = app.state.run_history
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    h.record(_spec(), _result(), workspace="user/a")  # 기간 없는 스펙
    c = TestClient(app)

    items = c.get("/run-history", params={"workspace": "user/a"}).json()

    assert items[0]["start_date"] is None and items[0]["end_date"] is None
    assert items[1]["start_date"] == "2023-01-02"
    assert items[1]["end_date"] == "2024-12-30"


def test_list_item_carries_experiment_counter():
    app = _app()
    h: RunHistory = app.state.run_history
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    h.record(_spec_period("2023-01-02", "2024-12-30"), _result(), workspace="user/a")
    c = TestClient(app)

    items = c.get("/run-history", params={"workspace": "user/a"}).json()

    assert items[0]["experiment_index"] == 2  # 최신 먼저
    assert items[0]["in_sample_repeat"] == 2
    assert items[1]["experiment_index"] == 1
    assert items[1]["in_sample_repeat"] == 1


def test_legacy_records_get_positional_experiment_index():
    """카운터가 없던 시절의 기록은 목록 위치로 번호를 매긴다 (빈칸 대신)."""
    app = _app()
    h: RunHistory = app.state.run_history
    for _ in range(3):
        rec = h.record(_spec(), _result(), workspace="user/a")
        rec.experiment_index = 0  # 구 기록 재현
    c = TestClient(app)

    items = c.get("/run-history", params={"workspace": "user/a"}).json()

    assert [it["experiment_index"] for it in items] == [3, 2, 1]
