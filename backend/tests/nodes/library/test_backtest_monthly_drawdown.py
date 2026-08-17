"""월별 수익률 행렬 + 드로다운 이벤트 (.scratch/product-benchmark/issues/06 A·B).

둘 다 **일별 자산곡선에서만** 나오는 순수 파생물이다 — 거래 시뮬레이션을
건드리지 않으므로 골든 회귀(test_backtest_metrics.py)와 독립적으로 검증한다.

- 월별: "수익이 몇 달에 몰려 있나"를 한 표에서 보게 하는 게 목적이라
  거래가 없는 달도 0.0으로 채워 열이 어긋나지 않아야 한다.
- 드로다운: MDD 숫자 하나가 못 답하는 "며칠 만에 회복했나"를 답한다.
"""

from __future__ import annotations

from datetime import date

import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams
from swing_trader.nodes.sim_adapter import _drawdown_events, _monthly_returns

from .test_backtest import _FakeDataSource, _FakeSubRunner, _make_ohlcv


def _curve(points: list[tuple[str, float]]) -> list[dict]:
    """(날짜, equity) → 곡선 포인트. drawdown은 러닝 피크로 채운다."""
    out: list[dict] = []
    peak = points[0][1]
    base = points[0][1]
    for d, v in points:
        peak = max(peak, v)
        out.append(
            {
                "date": d,
                "equity": v,
                "cumulative_return": v / base - 1.0,
                "drawdown": (v - peak) / peak if peak > 0 else 0.0,
            }
        )
    return out


# ─────────────────────────────────────────────────────────────────────
# (A) 월별·연도별 수익률
# ─────────────────────────────────────────────────────────────────────


def test_monthly_return_is_month_end_over_previous_month_end():
    """월 수익률 = 그 달 마지막 equity ÷ 직전 달 마지막 equity − 1."""
    m = _monthly_returns(
        _curve(
            [
                ("2024-01-02", 100.0),
                ("2024-01-31", 110.0),
                ("2024-02-01", 111.0),
                ("2024-02-29", 121.0),
            ]
        )
    )
    assert m["2024"]["01"] == pytest.approx(0.10)  # 100 → 110
    assert m["2024"]["02"] == pytest.approx(0.10)  # 110 → 121


def test_first_month_base_is_curve_start_not_previous_month():
    """첫 달의 기준선은 곡선 시작값 — 이전 달이 없다고 0.0으로 비우지 않는다."""
    m = _monthly_returns(_curve([("2024-03-04", 100.0), ("2024-03-29", 95.0)]))
    assert m["2024"]["03"] == pytest.approx(-0.05)


def test_untraded_months_are_zero_filled_for_twelve_columns():
    """거래 없는 달도 0.0 — 공백이면 12열 표가 어긋난다 (이슈 06 A)."""
    m = _monthly_returns(_curve([("2024-06-03", 100.0), ("2024-06-28", 105.0)]))
    assert sorted(k for k in m["2024"] if k != "YTD") == [
        f"{i:02d}" for i in range(1, 13)
    ]
    assert m["2024"]["01"] == 0.0
    assert m["2024"]["12"] == 0.0


def test_ytd_is_year_end_over_year_base_not_sum_of_months():
    """YTD는 월 수익률의 합이 아니라 복리 — 연말/연초 비율."""
    m = _monthly_returns(
        _curve(
            [
                ("2024-01-02", 100.0),
                ("2024-01-31", 110.0),
                ("2024-02-29", 121.0),
            ]
        )
    )
    assert m["2024"]["YTD"] == pytest.approx(0.21)  # 합(0.20)이 아니다


def test_multi_year_curve_chains_across_december():
    """다음 해 1월의 기준선은 전년 12월 말 — 연도 경계에서 끊기지 않는다."""
    m = _monthly_returns(
        _curve(
            [
                ("2023-12-01", 100.0),
                ("2023-12-28", 120.0),
                ("2024-01-31", 60.0),
            ]
        )
    )
    assert m["2023"]["12"] == pytest.approx(0.20)
    assert m["2023"]["YTD"] == pytest.approx(0.20)
    assert m["2024"]["01"] == pytest.approx(-0.50)  # 120 → 60
    assert m["2024"]["YTD"] == pytest.approx(-0.50)


def test_monthly_returns_reads_benchmark_series_with_value_key():
    """같은 자로 벤치마크 행도 만든다 — 값 키만 갈아끼운다."""
    curve = _curve([("2024-01-02", 100.0), ("2024-01-31", 110.0)])
    curve[0]["benchmark_equity"] = 100.0
    curve[1]["benchmark_equity"] = 105.0
    m = _monthly_returns(curve, value_key="benchmark_equity")
    assert m["2024"]["01"] == pytest.approx(0.05)


def test_monthly_returns_empty_curve_or_missing_key_is_empty_dict():
    assert _monthly_returns([]) == {}
    assert _monthly_returns(
        _curve([("2024-01-02", 100.0)]), value_key="benchmark_equity"
    ) == {}


def test_monthly_returns_zero_base_month_is_zero_not_crash():
    """자산 소진(0 이하) 구간의 비율은 미정의 — 0.0으로 두고 죽지 않는다."""
    m = _monthly_returns(
        _curve([("2024-01-02", 100.0), ("2024-01-31", 0.0), ("2024-02-29", 0.0)])
    )
    assert m["2024"]["01"] == pytest.approx(-1.0)
    assert m["2024"]["02"] == 0.0


# ─────────────────────────────────────────────────────────────────────
# (B) 드로다운 이벤트
# ─────────────────────────────────────────────────────────────────────


def test_drawdown_event_records_peak_trough_recovery():
    events = _drawdown_events(
        _curve(
            [
                ("2024-01-02", 100.0),  # 고점
                ("2024-01-03", 90.0),
                ("2024-01-04", 80.0),  # 저점
                ("2024-01-05", 95.0),
                ("2024-01-08", 100.0),  # 회복(고점 복귀)
                ("2024-01-09", 105.0),
            ]
        )
    )
    assert len(events) == 1
    e = events[0]
    assert e["peak_date"] == "2024-01-02"
    assert e["trough_date"] == "2024-01-04"
    assert e["recovery_date"] == "2024-01-08"
    assert e["depth"] == pytest.approx(-0.20)
    assert e["duration_days"] == 2  # 고점→저점 영업일
    assert e["recovery_days"] == 2  # 저점→회복 영업일


def test_unrecovered_drawdown_has_no_recovery_date():
    """곡선 끝까지 고점을 못 넘으면 회복일·회복 소요일은 None(= UI '미회복')."""
    events = _drawdown_events(
        _curve([("2024-01-02", 100.0), ("2024-01-03", 80.0), ("2024-01-04", 90.0)])
    )
    assert len(events) == 1
    assert events[0]["recovery_date"] is None
    assert events[0]["recovery_days"] is None
    assert events[0]["depth"] == pytest.approx(-0.20)


def test_drawdown_events_are_deepest_first_and_capped():
    """깊이 내림차순 상위 N개만 — 얕은 잔물결로 표를 채우지 않는다."""
    points: list[tuple[str, float]] = [("2024-01-01", 100.0)]
    # 깊이가 다른 하락-회복 6회 (1%, 2%, ... 6%)
    for i in range(1, 7):
        points.append((f"2024-02-{i * 2:02d}", 100.0 * (1 - i / 100)))
        points.append((f"2024-03-{i * 2:02d}", 100.0))
    events = _drawdown_events(_curve(points), top_n=5)
    assert len(events) == 5
    depths = [e["depth"] for e in events]
    assert depths == sorted(depths)  # 가장 깊은 것이 먼저
    assert depths[0] == pytest.approx(-0.06)


def test_monotonic_curve_has_no_drawdown_events():
    assert _drawdown_events(_curve([("2024-01-02", 100.0), ("2024-01-03", 101.0)])) == []
    assert _drawdown_events([]) == []


# ─────────────────────────────────────────────────────────────────────
# (C) 실제 런 배선 — metrics에 실려 나오는가
# ─────────────────────────────────────────────────────────────────────


def test_backtest_metrics_carry_monthly_returns_and_drawdown_events():
    """백테스트 결과 metrics에 두 파생물이 함께 실린다 (이력 저장 → 이슈 08)."""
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
    out = TradeNode(
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 2),
            end_date=date(2025, 1, 2),
            max_positions=1,
            hold_days=10,
        )
    ).run_meta(sub_runner, ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2)))
    m = out.iloc[0]["metrics"]
    assert set(m["monthly_returns"]["2025"]) == {f"{i:02d}" for i in range(1, 13)} | {
        "YTD"
    }
    assert m["drawdown_events"][0]["depth"] < -0.1  # 보유 중 −20% 구간
