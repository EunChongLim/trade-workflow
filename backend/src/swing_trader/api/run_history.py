"""실행 이력 REST — 이력을 AI 전용에서 사용자 1급 객체로 승격.

StreamSets 설계 중재('라이브 통계/영속 기록 분리, 이력은 History 탭') 채택분:
AI 도구 read_backtest_result와 같은 RunHistory를 공유하되, 사용자 표면은
전량(거래·curve)을 본다 (.scratch/streamsets-ux/issues/03, ADR 0010 계보).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_run_history
from ..run_history import RunRecord, backtest_period

router = APIRouter()

# 목록 요약에 노출할 메트릭 키 — 목록은 가볍게, 전량은 상세에서.
# metrics v2(일별 MTM 곡선 기반) 기준. ``metrics_version``이 없으면 v1 기록이라
# 프론트가 "구버전 지표" 배지를 달아 신·구 숫자를 섞어 비교하지 못하게 한다
# (.scratch/product-benchmark/issues/01 C).
_SUMMARY_METRIC_KEYS = (
    "total_return",
    "cagr",
    "excess_cagr",
    "max_drawdown",
    "sharpe_ratio",
    "win_rate",
    "trade_count",
    "metrics_version",
)


def _summary_item(rec: RunRecord, fallback_index: int) -> dict[str, Any]:
    """목록 한 줄. ``fallback_index``는 카운터가 없던 시절 기록의 위치 기반 번호.

    기간(start~end)은 스펙 스냅샷에서 읽으므로 옛 기록에도 소급 적용된다 —
    기간이 다른 런이 나란히 놓여도 구분되게 하는 게 목적
    (.scratch/product-benchmark/issues/06 C, 이슈 08이 이 컬럼에 의존).
    """
    metrics = rec.trade_summaries[0]["metrics"] if rec.trade_summaries else {}
    start, end = backtest_period(rec.spec_nodes)
    return {
        "run_id": rec.run_id,
        "at": rec.at.isoformat(),
        "workspace": rec.workspace,
        # 실행을 요청한 대화의 캔버스 — workspace와 다르면 AI 대리 실행이라
        # 프론트가 출처 배지를 단다 (이슈 ai-panel-backlog/09).
        "origin": rec.origin,
        "reference_time": rec.reference_time.isoformat() if rec.reference_time else None,
        "start_date": start,
        "end_date": end,
        "experiment_index": rec.experiment_index or fallback_index,
        "in_sample_repeat": rec.in_sample_repeat,
        "summary": {k: metrics.get(k) for k in _SUMMARY_METRIC_KEYS},
    }


def _full_record(rec: RunRecord) -> dict[str, Any]:
    return {
        "run_id": rec.run_id,
        "at": rec.at.isoformat(),
        "workspace": rec.workspace,
        "origin": rec.origin,
        "reference_time": rec.reference_time.isoformat() if rec.reference_time else None,
        "node_row_counts": rec.node_row_counts,
        "trade_summaries": rec.trade_summaries,
        "spec_nodes": rec.spec_nodes,
        "spec_edges": rec.spec_edges,
    }


@router.get("/run-history")
def list_run_history(
    workspace: str,
    history=Depends(get_run_history),
) -> list[dict[str, Any]]:
    if history is None:
        raise HTTPException(status_code=503, detail="run history unavailable")
    records = history.list_for(workspace)  # 최신순
    total = len(records)
    return [_summary_item(r, total - i) for i, r in enumerate(records)]


@router.get("/run-history/{run_id}")
def get_run_record(
    run_id: str,
    history=Depends(get_run_history),
) -> dict[str, Any]:
    if history is None:
        raise HTTPException(status_code=503, detail="run history unavailable")
    rec = history.find(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="run not found")
    return _full_record(rec)
