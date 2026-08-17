"""슬리피지 파라미터 + 가정 고지 데이터 (.scratch/product-benchmark/issues/03).

이 스위트의 1번 계약은 **기본값 0.0에서 기존 결과 바이트 동일**이다. 슬리피지는
옵트인이고, 켜지 않은 런의 거래 레코드·지표가 한 자리라도 움직이면 이 저장소의
전 검증 이력(손절 3→5%, 시황게이트 ON/OFF 등)이 통째로 무효가 된다 —
``_GOLDEN_METRICS``는 슬리피지 도입 *이전* 코드에서 뜬 값을 그대로 못 박은 것.

(A) 0.0 회귀 게이트 → (B) 슬리피지>0 수치 검증 → (C) metrics.assumptions 순.
"""

from __future__ import annotations

from datetime import date

import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams
from swing_trader.nodes.sim_adapter import BacktestParams, _net_return

from .test_backtest import _FakeDataSource, _FakeSubRunner, _make_ohlcv
from .test_backtest_metrics import _GOLDEN_TRADES, _golden_run, _records

# ─────────────────────────────────────────────────────────────────────
# (A) slippage_pct=0.0 회귀 게이트 — 도입 전 코드에서 뜬 값
# ─────────────────────────────────────────────────────────────────────

# 슬리피지 도입 *이전* 골든 시나리오의 metrics dict. 새로 붙는 assumptions는
# 계측 메타라 비교에서 제외한다(값이 아니라 파라미터 고지).
_GOLDEN_METRICS: dict[str, object] = {
    "avg_hold_days": 3.1666666666666665,
    "avg_return": 0.023606242739772118,
    "cagr": 2.1566621163869666,
    "calmar_ratio": 180.06119485122068,
    "equity_basis": "slot",
    "equity_depleted": False,
    "exposure": 0.7,
    "max_drawdown": -0.01197738423411526,
    "metrics_version": 2,
    "profit_factor": 2.706679944063109,
    "realized_max_drawdown": -0.026092336149577622,
    "sharpe_ratio": 8.048870428782022,
    "slot_return_approx": 0.07081872821931635,
    "sortino_ratio": 18.138595591029993,
    "total_return": 0.07081872821931645,
    "trade_count": 6,
    "trade_edge_ratio": 0.4110986521054806,
    "win_rate": 0.6666666666666666,
}


def _metrics_without_assumptions(df) -> dict[str, object]:
    return {k: v for k, v in df.iloc[0]["metrics"].items() if k != "assumptions"}


def test_slippage_defaults_to_zero():
    """미설정 = 슬리피지 0 — 옵트인이라 기본 런의 체결가가 움직이지 않는다."""
    assert BacktestParams.model_fields["slippage_pct"].default == 0.0
    assert TradeParams.model_fields["slippage_pct"].default == 0.0


def test_zero_slippage_keeps_golden_trade_records():
    """기본값(미설정)·명시 0.0 모두 도입 전 거래 레코드와 동일."""
    assert _records(_golden_run()) == _GOLDEN_TRADES
    assert _records(_golden_run(slippage_pct=0.0)) == _GOLDEN_TRADES


def test_zero_slippage_keeps_golden_metrics():
    """지표도 도입 전 값 그대로 — 부동소수점 재배열조차 없어야 한다."""
    assert _metrics_without_assumptions(_golden_run()) == _GOLDEN_METRICS
    assert _metrics_without_assumptions(_golden_run(slippage_pct=0.0)) == (
        _GOLDEN_METRICS
    )


def test_zero_slippage_keeps_capital_layer_records():
    """자본 레이어(사이징·주수·현금제약) 경로도 0.0에서 불변."""
    out = _golden_run(initial_capital=10_000_000, slippage_pct=0.0)
    assert _records(out) == _GOLDEN_TRADES
    assert list(out["shares"]) == [99986, 49992, 23457, 45343, 25164, 155453]


# ─────────────────────────────────────────────────────────────────────
# (B) slippage_pct>0 — 매수 ×(1+s) / 매도 ×(1−s)
# ─────────────────────────────────────────────────────────────────────

_TIME_BDAYS = [date(2025, 1, d) for d in (2, 3, 6, 7)]


def _time_exit_run(**overrides):
    """시간 청산만 있는 1종목 시나리오 — 체결가가 순수 시가/종가.

    손절·익절 임계는 진입가에서 파생되므로 슬리피지가 트리거 *시점*까지
    흔든다. 여기선 시간 청산만 두어 "체결가만" 악화되는 축을 분리한다.
    """
    ohlcv = _make_ohlcv(
        "A",
        dates=_TIME_BDAYS[1:],
        opens=[100.0, 105.0, 110.0],
        highs=[106.0, 109.0, 113.0],
        lows=[99.0, 104.0, 109.0],
        closes=[104.0, 108.0, 112.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=_TIME_BDAYS, names={"A": "에이"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": date(2025, 1, 2),
        "max_positions": 1,
        "hold_days": 2,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def test_slippage_raises_entry_price_and_lowers_exit_price():
    """매수는 ×(1+s)만큼 비싸게, 매도는 ×(1−s)만큼 싸게 체결된다."""
    s = 0.002
    row = _time_exit_run(slippage_pct=s).iloc[0]
    assert row["entry_price"] == pytest.approx(100.0 * (1.0 + s))
    assert row["exit_price"] == pytest.approx(112.0 * (1.0 - s))
    assert row["exit_reason"] == "time"


def test_slippage_flows_into_net_return():
    """순수익률은 악화된 체결가 위에서 수수료·세금을 다시 얹은 값과 정확히 일치."""
    s = 0.002
    row = _time_exit_run(slippage_pct=s).iloc[0]
    assert row["return_pct"] == pytest.approx(
        _net_return(100.0 * (1.0 + s), 112.0 * (1.0 - s), 0.00015, 0.0020)
    )
    # 슬리피지 없는 같은 런보다 반드시 나쁘다(왕복 2회 부과).
    assert row["return_pct"] < _time_exit_run().iloc[0]["return_pct"]


def test_slippage_reaches_capital_layer_pnl():
    """자본 레이어 ₩ 손익도 같은 체결가를 쓴다 — 두 경로가 자동 정합."""
    s = 0.002
    row = _time_exit_run(slippage_pct=s, initial_capital=10_000_000).iloc[0]
    shares = int(row["shares"])
    c, t = 0.00015, 0.0020
    expected = shares * 112.0 * (1.0 - s) * (1.0 - c - t) - shares * 100.0 * (
        1.0 + s
    ) * (1.0 + c)
    assert float(row["pnl"]) == pytest.approx(expected)


# ── limit_price: 도달 판정은 슬리피지 *전* 가격으로 ──


def _limit_run(entry_low: float, **overrides):
    ohlcv = _make_ohlcv(
        "A",
        dates=_TIME_BDAYS[1:],
        opens=[100.0, 105.0, 110.0],
        highs=[106.0, 109.0, 113.0],
        lows=[entry_low, 104.0, 109.0],
        closes=[104.0, 108.0, 112.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=_TIME_BDAYS, names={"A": "에이"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": date(2025, 1, 2),
        "max_positions": 1,
        "hold_days": 2,
        "entry_rule": "limit_price",
        "entry_limit_pct": -0.02,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def test_limit_reach_is_judged_before_slippage():
    """저가가 지정가에 정확히 닿으면 슬리피지가 있어도 체결 — 도달은 시장 데이터의
    문제, 체결가 악화는 별개. 체결가만 ×(1+s)."""
    s = 0.002
    limit = 100.0 * (1.0 - 0.02)
    out = _limit_run(entry_low=limit, slippage_pct=s)
    assert len(out) == 1
    assert out.iloc[0]["entry_price"] == pytest.approx(limit * (1.0 + s))


def test_limit_miss_stays_unfilled_regardless_of_slippage():
    """지정가에 못 닿으면 슬리피지가 커도 체결되지 않는다(판정에 s가 안 들어간다)."""
    limit = 100.0 * (1.0 - 0.02)
    assert len(_limit_run(entry_low=limit + 0.5, slippage_pct=0.05)) == 0
    assert len(_limit_run(entry_low=limit + 0.5)) == 0


def test_slippage_must_not_be_negative():
    with pytest.raises(ValueError):
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 2),
            end_date=date(2025, 1, 2),
            max_positions=1,
            hold_days=1,
            slippage_pct=-0.001,
        )


# ─────────────────────────────────────────────────────────────────────
# (C) metrics.assumptions — 가정 고지 배너의 값 출처
# ─────────────────────────────────────────────────────────────────────


def test_metrics_carry_assumptions_dict():
    """배너가 읽을 값은 전부 결과에 실려 온다(프론트 하드코딩 0)."""
    out = _golden_run(slippage_pct=0.001)
    assert out.iloc[0]["metrics"]["assumptions"] == {
        "commission_pct": 0.00015,
        "tax_pct": 0.0020,
        "slippage_pct": 0.001,
        "entry_rule": "next_day_open",
        "entry_limit_pct": None,
        "take_profit_pct": 0.10,
    }


def test_assumptions_carry_limit_rule_parameters():
    a = _limit_run(entry_low=98.0).iloc[0]["metrics"]["assumptions"]
    assert a["entry_rule"] == "limit_price"
    assert a["entry_limit_pct"] == pytest.approx(-0.02)
    assert a["take_profit_pct"] is None


def test_zero_trade_run_has_no_assumptions():
    """지표 자체가 없는 런엔 assumptions도 없다 — '없음'과 '0'을 섞지 않는다."""
    out = _limit_run(entry_low=99.5)
    assert len(out) == 0
    assert "metrics" not in out.columns
