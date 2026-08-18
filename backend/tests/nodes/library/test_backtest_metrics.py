"""백테스트 지표 정직성 + 코스피 벤치마크 (.scratch/product-benchmark/issues/01).

이 스위트의 1번 계약은 **거래 시뮬레이션 불변**이다. 계측(곡선·지표)을 고치는
작업이 진입/청산 결정을 건드리면 골든 회귀(``test_trade_records_are_unchanged``)가
가장 먼저 깨진다 — 지표 테스트보다 위에 둔 이유.

나머지는 (A) 일별 MTM 곡선, (B) 재정의 지표, (C) 옛 값 개명 보존,
(D) 벤치마크 병기 순.
"""

from __future__ import annotations

import math
import statistics
from datetime import date

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams
from swing_trader.nodes.sim_adapter import (
    _compute_curve_metrics,
    _daily_returns,
    _profit_factor,
)

from .test_backtest import _FakeDataSource, _FakeSubRunner, _make_ohlcv

# ─────────────────────────────────────────────────────────────────────
# 골든 시나리오 — 거래 레코드 회귀 게이트
# ─────────────────────────────────────────────────────────────────────

_BDAYS = [
    date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20, 21, 22)
]

_CLOSES = {
    "A": [100, 102, 105, 104, 107, 110, 112, 111, 113, 118, 120, 119, 121, 125, 124],
    "B": [50, 49, 48, 46, 44, 43, 42, 41, 40, 39, 38, 37, 36, 35, 34],
    "C": [200, 201, 199, 202, 203, 201, 200, 204, 205, 203, 206, 207, 205, 208, 209],
}


def _bars(ticker: str) -> pd.DataFrame:
    """종가 리스트에서 결정적 OHLC 생성 — open=전일 종가, high/low=±1% 여유."""
    closes = [float(c) for c in _CLOSES[ticker]]
    opens = [closes[0]] + closes[:-1]
    highs = [max(o, c) * 1.01 for o, c in zip(opens, closes)]
    lows = [min(o, c) * 0.99 for o, c in zip(opens, closes)]
    return _make_ohlcv(ticker, _BDAYS, opens, highs, lows, closes)


def _golden_run(**overrides):
    """골든 시나리오 실행 — 3종목·15영업일·손절/익절/시간청산 혼합."""
    ohlcv = pd.concat([_bars(t) for t in ("A", "B", "C")], ignore_index=True)
    ds = overrides.pop("ds", None) or _FakeDataSource(
        ohlcv=ohlcv, business_days=_BDAYS, names={"A": "에이", "B": "비", "C": "씨"}
    )
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 2): [
                {"ticker": "A", "score_x": 90.0},
                {"ticker": "B", "score_x": 80.0},
                {"ticker": "C", "score_x": 70.0},
            ],
            date(2025, 1, 8): [{"ticker": "C", "score_x": 85.0}],
            date(2025, 1, 14): [
                {"ticker": "B", "score_x": 60.0},
                {"ticker": "A", "score_x": 95.0},
            ],
        }
    )
    kwargs = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": date(2025, 1, 16),
        "max_positions": 2,
        "interval": 2,
        "hold_days": 6,
        "stop_loss_pct": 0.05,
        "take_profit_pct": 0.10,
        "sort_by_column": "score_x",
    }
    kwargs.update(overrides)
    params = TradeParams(**kwargs)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    return TradeNode(params).run_meta(sub_runner, ctx)


def _records(df: pd.DataFrame) -> list[tuple]:
    return [
        (
            r["ticker"],
            r["entry_date"].isoformat(),
            round(float(r["entry_price"]), 6),
            r["exit_date"].isoformat(),
            round(float(r["exit_price"]), 6),
            r["exit_reason"],
            round(float(r["return_pct"]), 9),
        )
        for _, r in df.iterrows()
    ]


# 지표 수술 *이전* 코드에서 뜬 거래 레코드. 이 값이 바뀌면 계측이 아니라
# 시뮬레이션을 건드린 것이다 (절대 제약 위반).
#
# **2026-08-19 의도적 갱신 — 창 밖 매매 제거** (N1). 시나리오의 캘린더는
# 2025-01-22까지지만 선언 창은 ``end_date=2025-01-16``이다. 예전 엔진은
# ``end_date + 60일`` 버퍼를 메인 루프까지 돌려 창 *밖에서* 신규 진입을
# 계속 냈고, 아래 세 줄이 그 산물이었다:
#
#   ("A", "2025-01-15", 113.0, "2025-01-21", 124.3, "take_profit",  0.097470379)
#   ("C", "2025-01-17", 206.0, "2025-01-22", 209.0, "end_of_data",  0.012229962)
#   ("B", "2025-01-22",  35.0, "2025-01-22",  34.0, "end_of_data", -0.030805379)
#
# - A(1/15 진입)는 창 안 진입이지만 청산이 창 밖(1/21) — 이제 1/16 종가
#   120으로 ``end_of_data`` 강제청산된다(관찰하지 않은 미래를 쓰지 않는다).
# - C(1/17 진입)·B(1/22 진입)는 **선언하지 않은 기간의 신규 매수**라 사라진다.
#
# 그래서 이 골든은 이제 "창이 닫혔다"의 회귀 증인이다 — 여기에 1/16을 넘는
# entry_date/exit_date가 다시 나타나면 버퍼 누수가 재발한 것이다.
_GOLDEN_TRADES: list[tuple] = [
    ("B", "2025-01-03", 50.0, "2025-01-07", 47.5, "stop_loss", -0.052184672),
    ("A", "2025-01-03", 100.0, "2025-01-09", 110.0, "take_profit", 0.097470379),
    ("C", "2025-01-08", 202.0, "2025-01-16", 206.0, "time", 0.017456787),
    ("A", "2025-01-15", 113.0, "2025-01-16", 120.0, "end_of_data", 0.059504791),
]


# 같은 시나리오 + 자본 레이어(initial_capital) 활성. 사이징·현금제약·주수가
# 얽힌 경로도 계측 수술에 무관함을 못 박는다.
_GOLDEN_TRADES_CAPITAL: list[tuple] = list(_GOLDEN_TRADES)
_GOLDEN_SHARES = [99986, 49992, 23457, 45343]


def test_trade_records_are_unchanged():
    """거래 레코드(종목·날짜·가격·사유·수익률)는 지표 수술 전후 동일."""
    assert _records(_golden_run()) == _GOLDEN_TRADES


def test_no_trade_crosses_the_declared_end_date():
    """선언 창 밖 매매 0건 — 진입도 청산도 곡선도 ``end_date``를 넘지 않는다.

    예전 엔진은 ``end_date + max(hold_days+60, 60)``일 버퍼를 메인 루프까지
    돌려 창 밖에서 신규 매수를 계속했다(그래서 화면의 "기간 …~…"이 거짓말).
    골든이 값을 못 박는다면 이 테스트는 *성질*을 못 박는다 — 시나리오를
    갈아끼워도 남는 계약.
    """
    out = _golden_run()
    end = date(2025, 1, 16)
    assert max(r["entry_date"] for _, r in out.iterrows()) <= end
    assert max(r["exit_date"] for _, r in out.iterrows()) <= end
    curve = out.iloc[0]["equity_curve"]
    assert date.fromisoformat(curve[-1]["date"]) == end
    # 캘린더는 1/22까지 있는데도 곡선이 창에서 끝난다 = 버퍼가 새지 않는다
    assert _BDAYS[-1] > end
    months = out.iloc[0]["metrics"]["monthly_returns"]
    assert set(months) == {"2025"}  # 2025-02 행이 생기지 않는다


def test_trade_records_are_unchanged_with_capital_layer():
    """자본 레이어를 켠 같은 시나리오도 거래 레코드 동일 (사이징 불변)."""
    out = _golden_run(initial_capital=10_000_000)
    assert _records(out) == _GOLDEN_TRADES_CAPITAL
    assert list(out["shares"]) == _GOLDEN_SHARES


# ─────────────────────────────────────────────────────────────────────
# (A) 일별 MTM 곡선 — 자본 레이어와 독립
# ─────────────────────────────────────────────────────────────────────


def _holding_dip_run(**overrides):
    """보유 중 −20% 평가손실 후 진입가로 복귀해 청산되는 1종목 시나리오.

    실현 손익만 보면 손실이 거의 없지만(청산가=진입가), 보유 중 평가손실은
    −20%다. 미실현 포함 MDD와 실현 기준 MDD를 가르는 리트머스.
    """
    bdays = [date(2025, 1, d) for d in (2, 3, 6, 7, 8)]
    ohlcv = _make_ohlcv(
        "A",
        dates=bdays[1:],
        opens=[100.0, 80.0, 90.0, 100.0],
        highs=[101.0, 101.0, 91.0, 101.0],
        lows=[99.0, 79.0, 89.0, 99.0],
        closes=[100.0, 80.0, 90.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays, names={"A": "에이"})
    sub_runner = _FakeSubRunner({date(2025, 1, 2): [{"ticker": "A"}]})
    kwargs = {
        "mode": "백테스트",
        "start_date": date(2025, 1, 2),
        "end_date": bdays[-1],
        "max_positions": 1,
        "hold_days": 10,  # 청산은 창 끝(1/8 종가 100)
    }
    kwargs.update(overrides)
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    out = TradeNode(TradeParams(**kwargs)).run_meta(sub_runner, ctx)
    return out, bdays


def test_equity_curve_has_one_point_per_business_day():
    """곡선은 이벤트축이 아니라 시간축 — 모든 영업일에 포인트 1개."""
    out, bdays = _holding_dip_run()
    curve = out.iloc[0]["equity_curve"]
    assert [p["date"] for p in curve] == [d.isoformat() for d in bdays]
    assert all(
        {"date", "equity", "cumulative_return", "drawdown"} <= set(p) for p in curve
    )
    assert out.iloc[0]["metrics"]["equity_basis"] == "slot"


def test_max_drawdown_includes_unrealized_holding_loss():
    """보유 중 평가손실이 MDD에 반영 — 실현 기준(옛 값)보다 깊다."""
    out, _ = _holding_dip_run()
    m = out.iloc[0]["metrics"]
    assert m["max_drawdown"] == pytest.approx(-0.20, abs=0.01)
    assert m["realized_max_drawdown"] > -0.01  # 실현만 보면 거의 무손실
    assert m["max_drawdown"] < m["realized_max_drawdown"]


def test_equity_curve_uses_capital_book_when_initial_capital_set():
    """initial_capital 설정 시 진실원본은 현금계좌 MTM — 같은 키·스키마로 노출."""
    out, bdays = _holding_dip_run(initial_capital=1_000_000)
    row = out.iloc[0]
    curve = row["equity_curve"]
    assert row["metrics"]["equity_basis"] == "capital"
    assert [p["date"] for p in curve] == [d.isoformat() for d in bdays]
    assert curve == row["capital_curve"]  # 같은 곡선 (분기 없음)
    assert curve[0]["equity"] == pytest.approx(1_000_000)
    assert curve[0]["cumulative_return"] == pytest.approx(0.0)


def test_exposure_is_daily_average_of_filled_slots():
    """exposure = 일별 (보유 수 / max_positions) 평균.

    5영업일 중 1/2은 미보유, 1/3~1/8 4일은 1슬롯 보유(max=1) → 4/5.
    """
    out, _ = _holding_dip_run()
    assert out.iloc[0]["metrics"]["exposure"] == pytest.approx(0.8)


# ─────────────────────────────────────────────────────────────────────
# (B) 지표 재정의 — 일별 수익률 기반, 연 252영업일
# ─────────────────────────────────────────────────────────────────────


def _curve(values: list[float]) -> list[dict]:
    """equity 리스트 → 곡선 포인트(날짜는 형식만 맞춘 더미)."""
    out: list[dict] = []
    peak = values[0]
    for i, v in enumerate(values):
        peak = max(peak, v)
        out.append(
            {
                "date": f"2025-01-{i + 1:02d}",
                "equity": v,
                "cumulative_return": v / values[0] - 1.0,
                "drawdown": (v - peak) / peak if peak > 0 else 0.0,
            }
        )
    return out


def test_total_return_is_compounded_from_curve_ends():
    m = _compute_curve_metrics(_curve([1.0, 1.1, 1.21]))
    assert m["total_return"] == pytest.approx(0.21)


def test_cagr_annualizes_by_252_business_days():
    curve = _curve([1.0, 1.05, 1.10])
    m = _compute_curve_metrics(curve)
    assert m["cagr"] == pytest.approx(1.10 ** (252 / 3) - 1.0)


def test_sharpe_is_annualized_from_daily_returns():
    curve = _curve([1.0, 1.01, 1.0201, 1.0, 1.02])
    rets = _daily_returns([p["equity"] for p in curve])
    expected = (
        statistics.mean(rets) / statistics.pstdev(rets) * math.sqrt(252)
    )
    assert _compute_curve_metrics(curve)["sharpe_ratio"] == pytest.approx(expected)


def test_sharpe_is_zero_when_returns_have_no_dispersion():
    """일별 수익률 표준편차 0(완전 평탄) → 0.0 (∞ 대신)."""
    assert _compute_curve_metrics(_curve([1.0, 1.0, 1.0]))["sharpe_ratio"] == 0.0


def test_sortino_uses_downside_deviation():
    """하방편차 = sqrt(Σ min(r,0)² / N) — 전체 표본 N으로 나눈다(MAR=0 관례)."""
    curve = _curve([1.0, 1.02, 0.99, 1.05, 1.01])
    rets = _daily_returns([p["equity"] for p in curve])
    dd = math.sqrt(sum(min(r, 0.0) ** 2 for r in rets) / len(rets))
    expected = statistics.mean(rets) / dd * math.sqrt(252)
    assert _compute_curve_metrics(curve)["sortino_ratio"] == pytest.approx(expected)


def test_sortino_is_defined_for_uniformly_declining_curve():
    """매일 균일하게 빠지는 최악 곡선도 하방편차는 0이 아니다 — 값이 나와야 한다.

    '손실들의 산포'로 재면 0이 되어 하방 없음(None)과 구별할 수 없다.
    """
    curve = _curve([1.0, 0.995, 0.995**2, 0.995**3])
    sortino = _compute_curve_metrics(curve)["sortino_ratio"]
    assert sortino is not None and sortino < 0


def test_sortino_is_none_without_downside():
    """하방이 없으면 정의 불가 — 0이나 ∞로 꾸미지 않고 None."""
    assert _compute_curve_metrics(_curve([1.0, 1.01, 1.02]))["sortino_ratio"] is None


def test_calmar_is_cagr_over_abs_mdd_and_none_when_no_drawdown():
    curve = _curve([1.0, 0.9, 1.2])
    m = _compute_curve_metrics(curve)
    assert m["calmar_ratio"] == pytest.approx(m["cagr"] / abs(m["max_drawdown"]))
    up_only = _compute_curve_metrics(_curve([1.0, 1.01, 1.02]))
    assert up_only["calmar_ratio"] is None  # MDD 0 → 나눗셈 불가


def test_cagr_is_none_when_equity_is_depleted():
    """자산이 0 이하로 소진되면 성장률이 정의되지 않는다 — 0.0으로 꾸미지 않는다.

    슬롯 산술 누적은 손실이 쌓이면 실제로 0 이하로 내려갈 수 있다
    (max_positions=5 · −5% 손절 100건). −120% 런이 '연 0.0% 성장'으로
    보고되면 이 이슈가 죽이려던 병(이름이 거짓말)이 재발한다.
    """
    m = _compute_curve_metrics(_curve([1.0, 0.4, -0.2]))
    assert m["total_return"] == pytest.approx(-1.2)
    assert m["cagr"] is None
    assert m["calmar_ratio"] is None  # cagr 미정의 → 전파
    assert m["equity_depleted"] is True


def test_equity_depleted_flag_is_false_on_normal_curve():
    assert _compute_curve_metrics(_curve([1.0, 0.9, 1.1]))["equity_depleted"] is False


def test_zero_trade_run_has_no_metrics_or_curve():
    """파이프라인 전체가 0거래면 metrics/곡선 컬럼 자체가 없다.

    지표가 '없음'과 '구버전'은 다른 상태다 — 프론트가 0거래 런에 구버전
    배지를 달지 않는 근거(경계 계약).
    """
    bdays = [date(2025, 1, d) for d in (2, 3, 6)]
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=bdays)
    sub_runner = _FakeSubRunner({date(2025, 1, 2): []})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 2),
        end_date=date(2025, 1, 2),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert len(out) == 0
    for col in ("metrics", "equity_curve", "capital_curve", "diagnostics"):
        assert col not in out.columns


def test_curve_metrics_empty_curve_is_empty_dict():
    assert _compute_curve_metrics([]) == {}


def test_profit_factor_is_gross_profit_over_gross_loss():
    trades = [{"return_pct": 0.10}, {"return_pct": 0.05}, {"return_pct": -0.03}]
    assert _profit_factor(trades) == pytest.approx(0.15 / 0.03)


def test_profit_factor_is_none_without_losses():
    assert _profit_factor([{"return_pct": 0.1}]) is None


def test_metrics_expose_version_and_new_keys():
    # v3 = v2 정의 + 선언 창 준수 (ADR 0011 개정 2026-08-19)
    m = _golden_run().iloc[0]["metrics"]
    assert m["metrics_version"] == 3
    assert set(m) >= {
        "total_return", "max_drawdown", "cagr", "sharpe_ratio", "sortino_ratio",
        "calmar_ratio", "profit_factor", "exposure", "equity_basis",
        "win_rate", "trade_count", "avg_return", "avg_hold_days",
        "slot_return_approx", "realized_max_drawdown", "trade_edge_ratio",
    }


# ─────────────────────────────────────────────────────────────────────
# (C) 하위호환 — 옛 숫자를 개명해 보존
# ─────────────────────────────────────────────────────────────────────


def test_legacy_metrics_preserve_old_values():
    """옛 total_return/max_drawdown/sharpe_ratio가 개명 키로 그대로 남는다."""
    out = _golden_run()
    m = out.iloc[0]["metrics"]
    returns = [float(r) for r in out["return_pct"]]
    # 옛 total_return = 거래별 수익률 산술합 ÷ max_positions
    assert m["slot_return_approx"] == pytest.approx(sum(returns) / 2)
    # 옛 sharpe = 거래별 평균 ÷ 거래별 표준편차 (기간 정규화 없음)
    assert m["trade_edge_ratio"] == pytest.approx(
        statistics.mean(returns) / statistics.pstdev(returns)
    )
    # 옛 MDD = 실현 손익만으로 그린 곡선의 최저 drawdown (다른 자 → 다른 숫자)
    from swing_trader.nodes.sim_adapter import _compute_realized_curve

    realized = _compute_realized_curve(
        [{"exit_date": d, "return_pct": r} for d, r in zip(out["exit_date"], returns)],
        2,
    )
    assert m["realized_max_drawdown"] == pytest.approx(
        min(p["drawdown"] for p in realized)
    )
    assert m["realized_max_drawdown"] != pytest.approx(m["max_drawdown"])


# ─────────────────────────────────────────────────────────────────────
# (D) 코스피 벤치마크 병기
# ─────────────────────────────────────────────────────────────────────


class _IndexDataSource(_FakeDataSource):
    """지수 일봉을 응답하는 fake — 벤치마크 경로 전용."""

    def __init__(self, index_closes: dict[date, float], **kwargs):
        super().__init__(**kwargs)
        self._index_closes = index_closes
        self.index_calls: list[tuple[str, date, date]] = []

    def get_index_ohlcv(self, index_code: str, start: date, end: date):
        self.index_calls.append((index_code, start, end))
        rows = [
            {
                "date": pd.Timestamp(d),
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": 0,
            }
            for d, c in sorted(self._index_closes.items())
            if start <= d <= end
        ]
        return pd.DataFrame(rows)


def _benchmark_run(index_closes: dict[date, float] | None, **overrides):
    ohlcv = pd.concat([_bars(t) for t in ("A", "B", "C")], ignore_index=True)
    ds = _IndexDataSource(
        index_closes=index_closes or {},
        ohlcv=ohlcv,
        business_days=_BDAYS,
        names={"A": "에이", "B": "비", "C": "씨"},
    )
    return _golden_run(ds=ds, **overrides), ds


# 골든 시나리오의 선언 창 마지막 영업일 — 캘린더(_BDAYS)는 1/22까지 있지만
# 곡선·벤치마크는 창(end_date=2025-01-16)에서 끝난다.
_WINDOW_END = date(2025, 1, 16)
_WINDOW_LAST_INDEX_CLOSE = 100.0 + _BDAYS.index(_WINDOW_END)


def test_benchmark_equity_is_normalized_buy_and_hold_on_every_point():
    """지수 buy&hold를 equity[0] 기준으로 정규화해 곡선 포인트마다 병기."""
    closes = {d: 100.0 + i for i, d in enumerate(_BDAYS)}
    out, ds = _benchmark_run(closes)
    curve = out.iloc[0]["equity_curve"]
    base_equity = curve[0]["equity"]
    assert curve[0]["benchmark_equity"] == pytest.approx(base_equity)
    assert curve[-1]["benchmark_equity"] == pytest.approx(
        base_equity * (_WINDOW_LAST_INDEX_CLOSE / 100.0)
    )
    # 기존 cutoff 경로(get_index_ohlcv)를 곡선 기간 = **선언 창** 안에서만 탄다
    code, start, end = ds.index_calls[0]
    assert code == "0001"  # 기본 = 코스피
    assert start == _BDAYS[0] and end == _WINDOW_END
    assert end < _BDAYS[-1]  # 캘린더가 더 길어도 창 밖은 조회하지 않는다


def test_benchmark_metrics_include_excess_beta_alpha():
    closes = {d: 100.0 + i for i, d in enumerate(_BDAYS)}
    out, _ = _benchmark_run(closes)
    m = out.iloc[0]["metrics"]
    curve = out.iloc[0]["equity_curve"]
    bench = [p["benchmark_equity"] for p in curve]
    r_s = _daily_returns([p["equity"] for p in curve])
    r_b = _daily_returns(bench)
    var_b = statistics.pvariance(r_b)
    mean_s, mean_b = statistics.mean(r_s), statistics.mean(r_b)
    cov = sum((a - mean_s) * (b - mean_b) for a, b in zip(r_s, r_b)) / len(r_b)

    assert m["benchmark_return"] == pytest.approx(
        _WINDOW_LAST_INDEX_CLOSE / 100.0 - 1.0
    )
    assert m["benchmark_cagr"] == pytest.approx(
        (_WINDOW_LAST_INDEX_CLOSE / 100.0) ** (252 / len(curve)) - 1.0
    )
    assert m["benchmark_max_drawdown"] == pytest.approx(0.0)  # 단조 상승
    assert m["excess_cagr"] == pytest.approx(m["cagr"] - m["benchmark_cagr"])
    assert m["beta"] == pytest.approx(cov / var_b)
    assert m["alpha"] == pytest.approx((mean_s - m["beta"] * mean_b) * 252)


def test_benchmark_absent_when_index_lookup_fails():
    """지수 조회 실패는 경고 후 벤치마크 없이 진행 — 발굴 결과를 버리지 않는다."""
    out = _golden_run()  # _FakeDataSource는 get_index_ohlcv 미구현(raise)
    m = out.iloc[0]["metrics"]
    assert _records(out) == _GOLDEN_TRADES  # 거래는 그대로
    assert "benchmark_return" not in m
    assert "beta" not in m
    assert all(
        "benchmark_equity" not in p for p in out.iloc[0]["equity_curve"]
    )


def test_benchmark_skipped_when_ticker_is_none():
    closes = {d: 100.0 + i for i, d in enumerate(_BDAYS)}
    out, ds = _benchmark_run(closes, benchmark_ticker=None)
    assert ds.index_calls == []  # 조회 자체를 안 한다
    assert "benchmark_return" not in out.iloc[0]["metrics"]


def test_benchmark_forward_fills_missing_index_days():
    """지수 결손일(휴장 등)은 직전 종가 이월 — 포인트마다 값 1개."""
    closes = {d: 100.0 + i for i, d in enumerate(_BDAYS) if i % 2 == 0}
    out, _ = _benchmark_run(closes)
    curve = out.iloc[0]["equity_curve"]
    assert all("benchmark_equity" in p for p in curve)
    base = curve[0]["equity"]
    # index 1(결손) = index 0 종가 이월
    assert curve[1]["benchmark_equity"] == pytest.approx(base)
    assert curve[2]["benchmark_equity"] == pytest.approx(base * 102.0 / 100.0)
