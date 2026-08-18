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
# 2026-08-19 갱신: 창 밖 매매 제거(N1)로 골든 시나리오의 거래가 6→4건이 되고
# 곡선이 15→11 영업일(=선언 창)로 줄었다. 슬리피지와는 무관한 변경이라
# **s=0 회귀 게이트의 역할은 그대로다** — 여기 값은 "창을 닫은 뒤" 기준선이고,
# 슬리피지를 건드려 이 값이 움직이면 여전히 s가 새는 것이다.
# (변경 전: trade_count 6 · total_return 0.070819 · max_drawdown −0.011977 ·
#  win_rate 0.6667 · exposure 0.7 — 그 숫자는 2025-01-17·01-22 신규 매수라는
#  선언하지 않은 기간의 거래를 포함하고 있었다.)
_GOLDEN_METRICS: dict[str, object] = {
    "avg_hold_days": 3.25,
    "avg_return": 0.030561821415475955,
    "cagr": 2.892919589275727,
    "calmar_ratio": 290.7384187222098,
    "equity_basis": "slot",
    "equity_depleted": False,
    "exposure": 0.6363636363636364,
    "max_drawdown": -0.009950248756218931,
    "metrics_version": 3,
    "profit_factor": 3.3425898884849876,
    "realized_max_drawdown": -0.026092336149577622,
    "sharpe_ratio": 11.1408702481367,
    "slot_return_approx": 0.06112364283095191,
    "sortino_ratio": 28.632503361085114,
    "total_return": 0.06112364283095184,
    "trade_count": 4,
    "trade_edge_ratio": 0.5503915864146467,
    "win_rate": 0.75,
}


# 비교에서 빼는 키 — 성과 *값*이 아니라 (a) 파라미터 고지(assumptions, 이슈 03),
# (b) 같은 곡선을 다르게 자른 표현(월별 행렬·드로다운 구간, 이슈 06). 후자는
# equity_curve의 순수 파생이라 곡선을 못 박는 total_return·max_drawdown이
# 그대로면 함께 그대로다 — 전용 스위트(test_backtest_monthly_drawdown.py)가 잰다.
_NON_VALUE_KEYS = frozenset({"assumptions", "monthly_returns", "drawdown_events"})


def _metrics_without_assumptions(df) -> dict[str, object]:
    return {
        k: v for k, v in df.iloc[0]["metrics"].items() if k not in _NON_VALUE_KEYS
    }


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
    assert list(out["shares"]) == [99986, 49992, 23457, 45343]


# ─────────────────────────────────────────────────────────────────────
# (B) slippage_pct>0 — 매수 ×(1+s) / 매도 ×(1−s)
# ─────────────────────────────────────────────────────────────────────

_TIME_BDAYS = [date(2025, 1, d) for d in (2, 3, 6, 7)]


def _bars_run(*, opens, highs, lows, closes, **overrides):
    """_TIME_BDAYS 위 1종목 시간청산 시나리오 — 바(bar)만 갈아끼운다."""
    ohlcv = _make_ohlcv(
        "A",
        dates=_TIME_BDAYS[1:],
        opens=opens,
        highs=highs,
        lows=lows,
        closes=closes,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=_TIME_BDAYS, names={"A": "에이"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": _TIME_BDAYS[-1],
        "max_positions": 1,
        "hold_days": 2,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def _time_exit_run(**overrides):
    """시간 청산만 있는 1종목 시나리오 — 체결가가 순수 시가/종가.

    손절·익절 임계는 진입가에서 파생되므로 슬리피지가 트리거 *시점*까지
    흔든다. 여기선 시간 청산만 두어 "체결가만" 악화되는 축을 분리한다.
    """
    return _bars_run(
        opens=[100.0, 105.0, 110.0],
        highs=[106.0, 109.0, 113.0],
        lows=[99.0, 104.0, 109.0],
        closes=[104.0, 108.0, 112.0],
        **overrides,
    )


def _flat_exit_close_run(**overrides):
    """청산일(01-07) 종가를 직전일(01-06)과 **같은 108**로 맞춘 시나리오.

    같은 가격을 하루는 *미실현* 경로(보유 종가 MTM)로, 다음 날은 *확정* 경로
    (청산 체결가)로 재게 만드는 자다 — 두 경로가 같은 계산이면 곡선에 점프가 0.
    """
    return _bars_run(
        opens=[100.0, 105.0, 108.0],
        highs=[106.0, 109.0, 109.0],
        lows=[99.0, 104.0, 107.0],
        closes=[104.0, 108.0, 108.0],
        **overrides,
    )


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
        "end_date": _TIME_BDAYS[-1],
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


# ── 매도 슬리피지는 *모든* 청산 경로에 붙는다 ──
#
# 배너가 "왕복 = 수수료×2 + 세금 + 슬리피지×2"라고 말하는 이상, 일부 청산
# 경로만 슬리피지가 빠지면 고지가 스스로를 배신한다. 특히 청산 역할을 배선한
# 6층 파이프라인이 이 저장소의 주력 워크플로다.


def test_end_of_data_exit_gets_sell_slippage():
    """데이터 끝 강제청산(마지막 종가)도 ×(1−s)."""
    s = 0.002
    row = _time_exit_run(hold_days=99, slippage_pct=s).iloc[0]
    assert row["exit_reason"] == "end_of_data"
    assert row["exit_price"] == pytest.approx(112.0 * (1.0 - s))
    assert row["return_pct"] == pytest.approx(
        _net_return(100.0 * (1.0 + s), 112.0 * (1.0 - s), 0.00015, 0.0020)
    )


def test_end_of_data_exit_unchanged_at_zero_slippage():
    assert _time_exit_run(hold_days=99).iloc[0]["exit_price"] == pytest.approx(
        112.0
    )


class _LiquidationSubRunner(_FakeSubRunner):
    """청산 역할이 배선된 sub-runner — 지정한 날 지정 체결가로 청산 행을 낸다.

    노드가 결정(대상·사유·체결가)을 내고 엔진이 체결·자본 반영을 하는 ADR 0008
    경계를 그대로 시늉한다.
    """

    def __init__(self, per_time_rows, exits: dict[date, list[dict]]):
        super().__init__(per_time_rows, roles=("발굴", "청산"))
        self._exits = exits

    def run_role_at(self, role, reference_time, *, watchlist=None, positions=None):
        from swing_trader.nodes import PipelineResult

        if role == "청산":
            rows = self._exits.get(reference_time, [])
            return PipelineResult(
                node_results={self._terminal_id: rows},
                terminal_node_ids=[self._terminal_id],
            )
        return super().run_role_at(
            role, reference_time, watchlist=watchlist, positions=positions
        )


def _liquidation_run(**overrides):
    """청산 역할 배선 — 1/6에 노드가 종가 108로 청산 결정."""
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
    sub_runner = _LiquidationSubRunner(
        {date(2025, 1, 2): [{"ticker": "A"}]},
        exits={
            date(2025, 1, 6): [
                {"ticker": "A", "exit_price": 108.0, "exit_reason": "ma_break"}
            ]
        },
    )
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": _TIME_BDAYS[-1],
        "max_positions": 1,
        "hold_days": 99,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def test_liquidation_role_exit_gets_sell_slippage():
    """청산 노드가 낸 체결가에도 엔진이 ×(1−s)를 얹는다.

    결정(얼마에 팔기로 했나)은 노드, 체결 악화(실제로 얼마에 팔렸나)는 엔진
    — ADR 0008 경계를 지키면서 슬리피지는 엔진 쪽에 남는다.
    """
    s = 0.002
    row = _liquidation_run(slippage_pct=s).iloc[0]
    assert row["exit_reason"] == "ma_break"
    assert row["exit_date"] == date(2025, 1, 6)
    assert row["exit_price"] == pytest.approx(108.0 * (1.0 - s))


def test_liquidation_role_exit_unchanged_at_zero_slippage():
    row = _liquidation_run().iloc[0]
    assert row["exit_price"] == pytest.approx(108.0)
    assert row["exit_reason"] == "ma_break"


_BREAKER_BDAYS = [date(2025, 1, d) for d in (2, 3, 6, 7)]


def _breaker_run(**overrides):
    """계좌 차단기 시나리오 — 1/3 시가 100 진입 후 1/7 종가 88에서 차단.

    차단선: 손실 ≥ 계좌 10% ⇔ 종가 ≲ 진입가/1.1. 1/6 종가 93은 통과,
    1/7 종가 88은 차단 — 양쪽 다 여유 있는 마진이라 s가 커져도 날짜가
    흔들리는지 바로 드러난다.
    """
    ohlcv = _make_ohlcv(
        "A",
        dates=_BREAKER_BDAYS[1:],
        opens=[100.0, 95.0, 92.0],
        highs=[101.0, 96.0, 93.0],
        lows=[99.0, 92.0, 87.0],
        closes=[100.0, 93.0, 88.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=_BREAKER_BDAYS, names={"A": "에이"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": _BREAKER_BDAYS[-1],
        "max_positions": 1,
        "hold_days": 99,  # 시간 청산은 안 닿게 — 차단기만
        "initial_capital": 1_000_000,
        "account_stop_pct": 0.10,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def test_account_breaker_exit_gets_sell_slippage():
    """차단기 종가 청산도 ×(1−s)."""
    s = 0.001
    row = _breaker_run(slippage_pct=s).iloc[0]
    assert row["exit_reason"] == "account_block"
    assert row["exit_price"] == pytest.approx(88.0 * (1.0 - s))


def test_account_breaker_judgement_uses_raw_close_not_fill_price():
    """차단 *판정*은 시장 종가·계좌 평가로 하고, 슬리피지는 *체결*만 악화시킨다.

    판정 입력(계좌 equity·당일 종가)에 s를 미리 먹이면 실제보다 이른 날에
    차단이 걸린다 — 여기선 1/6(종가 93, 차단선 밖)에 걸려버린다. 같은 날
    (1/7)에 같은 사유로 걸리고 체결가만 깎이는지 고정한다.

    (진입가는 매수 슬리피지가 이미 반영된 실제 취득원가라 판정에 그대로
    쓰인다 — 그 진입은 정말로 더 비쌌기 때문이다. 즉 s가 판정에 미치는
    유일한 경로는 취득원가이고, 종가·평가액 쪽으로는 새지 않는다.)
    """
    base = _breaker_run().iloc[0]
    slipped = _breaker_run(slippage_pct=0.001).iloc[0]
    assert base["exit_date"] == date(2025, 1, 7)
    assert slipped["exit_date"] == base["exit_date"]
    assert slipped["exit_reason"] == base["exit_reason"] == "account_block"
    assert base["exit_price"] == pytest.approx(88.0)
    assert slipped["exit_price"] < base["exit_price"]


def test_account_breaker_pnl_uses_slipped_fill_price():
    """₩ 손익도 깎인 체결가 기준 — 퍼센트/원화 두 모델이 같은 체결가를 본다."""
    s = 0.001
    row = _breaker_run(slippage_pct=s).iloc[0]
    shares = int(row["shares"])
    c, t = 0.00015, 0.0020
    entry = 100.0 * (1.0 + s)
    expected = shares * 88.0 * (1.0 - s) * (1.0 - c - t) - shares * entry * (
        1.0 + c
    )
    assert float(row["pnl"]) == pytest.approx(expected)


def _breaker_edge_run(**overrides):
    """차단 경계 시나리오 — 종가 92는 진입가 100에선 통과, 102에선 차단.

    차단선 ⇔ 종가 ≲ 진입가/1.1 (100/1.1=90.9 · 102/1.1=92.7). 매수 슬리피지
    2%가 취득원가를 100→102로 올리면 같은 종가에서 차단이 앞당겨진다.
    """
    ohlcv = _make_ohlcv(
        "A",
        dates=_BREAKER_BDAYS[1:],
        opens=[100.0, 95.0, 92.0],
        highs=[101.0, 96.0, 93.0],
        lows=[99.0, 91.0, 91.0],
        closes=[100.0, 92.0, 92.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=_BREAKER_BDAYS, names={"A": "에이"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs: dict = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": _BREAKER_BDAYS[-1],
        "max_positions": 1,
        "hold_days": 99,
        "initial_capital": 1_000_000,
        "account_stop_pct": 0.10,
        "benchmark_ticker": None,
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)


def test_buy_slippage_can_advance_account_block_via_cost_basis():
    """취득원가가 오르면 같은 종가에서도 평가손실이 커져 차단이 앞당겨진다.

    이건 버그가 아니라 s가 판정에 닿는 *유일하게 정당한* 경로다 — 그 진입이
    실제로 더 비쌌으니 평가손실도 실제로 더 크다. 종가·계좌 평가 쪽으로는
    새지 않는다는 것은 test_account_breaker_judgement_uses_raw_close...가
    반대편에서 잡는다.
    """
    base = _breaker_edge_run().iloc[0]
    slipped = _breaker_edge_run(slippage_pct=0.02).iloc[0]
    assert base["exit_reason"] == "end_of_data"
    assert base["exit_date"] == date(2025, 1, 7)
    assert slipped["exit_reason"] == "account_block"
    assert slipped["exit_date"] == date(2025, 1, 6)  # 하루 앞당겨짐
    assert slipped["exit_price"] == pytest.approx(92.0 * (1.0 - 0.02))


# ── 슬롯 자산곡선의 미실현분도 "지금 팔면 얼마" ──


def test_slot_curve_unrealized_includes_sell_slippage():
    """보유 중 평가도 매도 슬리피지까지 반영 — 확정분과 같은 자.

    미실현에만 s가 빠지면 곡선이 보유 내내 낙관 쪽으로 기울고, 청산하는
    순간 정확히 s만큼 아래로 점프한다(_SlotBook 설계가 막으려던 현상).
    """
    s = 0.002
    curve = _time_exit_run(slippage_pct=s).iloc[0]["equity_curve"]
    by_date = {p["date"]: p["equity"] for p in curve}
    held = _net_return(
        100.0 * (1.0 + s), 108.0 * (1.0 - s), 0.00015, 0.0020
    )
    assert by_date["2025-01-06"] == pytest.approx(1.0 + held)


def test_slot_curve_has_no_slippage_jump_on_exit_day():
    """청산일에 곡선이 점프하지 않는다 — 미실현↔확정 경계의 불연속 0.

    청산일 종가를 직전일과 **같은 108**로 맞춘 시나리오라, 01-06은 *미실현*
    경로(보유 종가 MTM)로 108을 재고 01-07은 *확정* 경로(청산 체결가)로 같은
    108을 잰다. 두 경로가 같은 자(매도 슬리피지·수수료·세금)를 쓰면 두 날의
    equity가 정확히 같아야 한다. 미실현에서 s만 빠지면 01-06만 위로 뜨고
    청산 순간 딱 그만큼 아래로 떨어진다 — 그 점프를 여기서 잰다.
    s를 크게 잡아 구멍이 있으면 바로 드러나게 한다.
    """
    s = 0.01
    row = _flat_exit_close_run(slippage_pct=s).iloc[0]
    assert row["exit_reason"] == "time"  # 시나리오 전제(시간 청산) 고정
    assert row["exit_price"] == pytest.approx(108.0 * (1.0 - s))
    by_date = {p["date"]: p["equity"] for p in row["equity_curve"]}
    assert by_date["2025-01-07"] == pytest.approx(by_date["2025-01-06"])


def test_slot_curve_unchanged_at_zero_slippage():
    """s=0이면 곡선이 도입 전과 바이트 동일 (×1.0은 정확한 부동소수점 연산)."""
    curve = _time_exit_run().iloc[0]["equity_curve"]
    by_date = {p["date"]: p["equity"] for p in curve}
    assert by_date["2025-01-06"] == 1.0 + _net_return(
        100.0, 108.0, 0.00015, 0.0020
    )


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
