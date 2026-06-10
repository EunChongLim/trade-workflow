"""RunHistory — 최근 실행 결과 ring buffer (AI 패널 read_backtest_result의 데이터원)."""
from datetime import date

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


def test_trades_truncated_to_50_rows():
    h = RunHistory(maxlen=2)
    res = _result()
    res.node_results["bt"] = res.node_results["bt"] * 120
    h.record(_spec_with_trade(), res)
    s = h.latest(0).trade_summaries[0]
    assert s["trade_count"] == 120 and len(s["trades"]) == 50
