"""S3b 엔진 봉 일반화 — intraday에서 하루 내 왕복이 성립함을 고정.

D 경로의 비트 동일은 골든 런(scripts/golden_backtest.py)이 지킨다. 이 파일은
반대쪽 — BarKey 시간 원자가 일봉의 3중 금지(익일 진입 고정·당일 청산 금지·
하루 1스텝)를 "같은 봉 금지"로 일반화해, intraday에서:

  1. 신호 봉의 **다음 봉**에 진입한다 (차봉 진입 — 신호 봉 체결 금지)
  2. **같은 날 안에서** 진입→청산 왕복이 성립한다 (entry_date == exit_date)
  3. 같은 봉 진입·청산은 여전히 금지된다 (진입 봉에서는 청산 검사 자체가 skip)

주의: SUPPORTED_TIMEFRAMES는 아직 {"D"}다(ADR 0013 — 가드가 능력보다 먼저).
여기서는 monkeypatch로 문을 열고 엔진 격자만 검증한다 — S5가 실제로 문을 열
때 이 동작이 준비돼 있음을 지금 고정하는 것이 목적.
"""

from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import pytest

from swing_trader.nodes import pipeline as pipeline_mod
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.sim_adapter import BacktestParams, run_backtest

D1 = date(2026, 8, 20)
D2 = date(2026, 8, 21)


class _FakeIntradayDS:
    """15m 격자 전 봉에 결정적 가격을 주는 fake.

    가격 경로: 모든 봉 open=100, high=106, low=99, close=100 — take_profit 5%가
    진입 다음 봉에서 즉시 걸린다(high 106 ≥ 105).
    """

    def get_business_days(self, start, end):
        return [d for d in (D1, D2) if start <= d <= end]

    def get_intraday_ohlcv(self, tickers, start, end, timeframe="1m"):
        rows = []
        for t in tickers:
            for d in (D1, D2):
                for h, m in self._grid():
                    ts = datetime.combine(d, time(h, m))
                    if start <= ts <= end:
                        rows.append(
                            {
                                "ticker": t, "ts": ts,
                                "open": 100.0, "high": 106.0,
                                "low": 99.0, "close": 100.0, "volume": 10,
                            }
                        )
        return pd.DataFrame(
            rows,
            columns=["ticker", "ts", "open", "high", "low", "close", "volume"],
        )

    @staticmethod
    def _grid():
        out = []
        h, m = 9, 15
        while (h, m) <= (15, 15):
            out.append((h, m))
            m += 15
            if m >= 60:
                h, m = h + 1, m - 60
        out.append((15, 30))
        return out

    def get_ohlcv(self, tickers, start, end):
        rows = [
            {
                "ticker": t, "date": pd.Timestamp(d),
                "open": 100.0, "high": 106.0, "low": 99.0,
                "close": 100.0, "volume": 10,
            }
            for t in tickers
            for d in (D1, D2)
            if start <= d <= end
        ]
        return pd.DataFrame(
            rows, columns=["ticker", "date", "open", "high", "low", "close", "volume"]
        )

    def get_ticker_names(self, tickers):
        return pd.DataFrame([{"ticker": t, "name": f"명{t}"} for t in tickers])


class _FakeSubRunner:
    """발굴만 있는 최소 sub_runner — D1 발굴에 종목 1개."""

    def has_role(self, role):
        return False  # 퇴출·타점·청산 미배선 (빈통과/스칼라 경로)

    def run_role_at(self, role, reference_time, **kw):
        assert role == "발굴"

        class _R:
            terminal_node_ids = ["src"]
            node_results = {
                "src": (
                    [{"ticker": "005930", "name": "삼성전자"}]
                    if reference_time == D1
                    else []
                )
            }

        return _R()


@pytest.fixture
def open_15m(monkeypatch):
    monkeypatch.setattr(
        pipeline_mod, "SUPPORTED_TIMEFRAMES", frozenset({"D", "15m"})
    )


def _params(**over) -> BacktestParams:
    base = dict(
        start_date=D1,
        end_date=D2,
        max_positions=1,
        timeframe="15m",
        take_profit_pct=0.05,
    )
    base.update(over)
    return BacktestParams(**base)


def test_intraday_round_trip_within_one_day(open_15m):
    df = run_backtest(
        _params(), _FakeSubRunner(), ExecutionContext(data_source=_FakeIntradayDS())
    )
    assert len(df) == 1
    trade = df.iloc[0]
    # D1 세션 마지막 봉 발굴 → 타점(빈통과) 선택 → **다음 봉** = D2 첫 봉 진입
    assert trade["entry_date"] == D2
    # take 5%가 진입 다음 봉에서 걸림 — 같은 날 청산 (일봉에선 불가능했던 왕복)
    assert trade["exit_date"] == D2
    assert trade["exit_reason"] == "take_profit"
    assert trade["exit_price"] == pytest.approx(105.0)
    # 일 단위 hold_days는 0 — 하루 안의 왕복이라는 사실이 그대로 드러난다
    assert trade["hold_days"] == 0


def test_same_bar_entry_exit_is_banned(open_15m):
    # hold_bars=1: 진입 봉(bars_held=0)에서는 청산 검사 자체가 skip되고,
    # 다음 봉(bars_held=1)에서 시간 청산이 걸린다 — "같은 봉 금지"의 관측면.
    df = run_backtest(
        _params(take_profit_pct=None, hold_bars=1),
        _FakeSubRunner(),
        ExecutionContext(data_source=_FakeIntradayDS()),
    )
    assert len(df) == 1
    assert df.iloc[0]["exit_reason"] == "time"
    assert df.iloc[0]["entry_date"] == D2
    assert df.iloc[0]["exit_date"] == D2


def test_daily_equity_curve_stays_daily_for_intraday(open_15m):
    # ADR 0011 불변 — intraday 런도 자산곡선 포인트는 영업일당 1개.
    df = run_backtest(
        _params(), _FakeSubRunner(), ExecutionContext(data_source=_FakeIntradayDS())
    )
    curve = df.iloc[0]["equity_curve"]
    assert [p["date"] for p in curve] == [D1.isoformat(), D2.isoformat()]


def test_engine_refuses_unsupported_timeframe():
    # 15m은 S5에서 개방 — 아직 닫힌 5m으로 엔진 자체 가드를 검증한다.
    with pytest.raises(ValueError) as e:
        run_backtest(
            _params(timeframe="5m"),
            _FakeSubRunner(),
            ExecutionContext(data_source=_FakeIntradayDS()),
        )
    assert "5m" in str(e.value)
    assert "ADR 0013" in str(e.value)


# ── S5 — spec/context 주입·세션 마감 청산·intraday 계측 ─────────────────────


class _ParamsNoTimeframe:
    """TradeParams처럼 timeframe 속성이 없는 duck-type — context 폴백 검증."""

    def __init__(self, **kw):
        base = dict(
            start_date=D1, end_date=D2, max_positions=1,
            interval=1, entry_rule="next_day_open", entry_limit_pct=None,
            hold_days=None, stop_loss_pct=None, take_profit_pct=0.05,
            initial_capital=None, compounding=True, commission_pct=0.0,
            tax_pct=0.0, slippage_pct=0.0, sort_by_column=None,
            account_stop_pct=None, block_readd_same_day=False,
            benchmark_ticker=None,
        )
        base.update(kw)
        for k, v in base.items():
            setattr(self, k, v)


def test_engine_falls_back_to_context_timeframe(open_15m):
    # TradeParams(노드 표면)에는 timeframe이 없다 — spec.timeframe이 컨텍스트로
    # 전파되고 엔진이 그것을 따른다 (ADR 0014 S5의 핵심 배선).
    ctx = ExecutionContext(data_source=_FakeIntradayDS(), timeframe="15m")
    df = run_backtest(_ParamsNoTimeframe(), _FakeSubRunner(), ctx)
    assert len(df) == 1
    assert df.iloc[0]["exit_reason"] == "take_profit"
    assert df.iloc[0]["entry_date"] == D2 and df.iloc[0]["exit_date"] == D2


class _TsRecordingRunner(_FakeSubRunner):
    def __init__(self):
        self.calls: list[tuple] = []

    def run_role_at(self, role, reference_time, **kw):
        self.calls.append((role, reference_time, kw.get("reference_ts")))
        return super().run_role_at(role, reference_time, **kw)


def test_engine_injects_reference_ts_per_bar(open_15m):
    runner = _TsRecordingRunner()
    run_backtest(
        _params(), runner, ExecutionContext(data_source=_FakeIntradayDS())
    )
    discover = [c for c in runner.calls if c[0] == "발굴"]
    # 발굴은 세션 마지막 봉 — reference_ts = 그날 15:30
    assert discover[0][1] == D1
    assert discover[0][2] == datetime.combine(D1, time(15, 30))


def test_no_overnight_by_default_closes_at_session_end(open_15m):
    # 손익 규칙이 안 걸려도(넓은 take) 세션 마감에 강제청산 — 하룻밤 미보유.
    df = run_backtest(
        _params(take_profit_pct=9.99),
        _FakeSubRunner(),
        ExecutionContext(data_source=_FakeIntradayDS()),
    )
    assert len(df) == 1
    t = df.iloc[0]
    assert t["exit_reason"] == "end_of_session"
    assert t["entry_date"] == D2 and t["exit_date"] == D2
    assert t["exit_price"] == pytest.approx(100.0)  # 마지막 봉 종가


def test_overnight_true_carries_to_window_end(open_15m):
    df = run_backtest(
        _params(take_profit_pct=9.99, overnight=True),
        _FakeSubRunner(),
        ExecutionContext(data_source=_FakeIntradayDS()),
    )
    assert len(df) == 1
    assert df.iloc[0]["exit_reason"] == "end_of_data"  # 창 끝 강제청산


def test_intraday_trades_carry_hold_bars_and_diagnostics(open_15m):
    df = run_backtest(
        _params(), _FakeSubRunner(), ExecutionContext(data_source=_FakeIntradayDS())
    )
    t = df.iloc[0]
    assert t["hold_bars"] == 1  # 차봉 진입 → 다음 봉 take
    m = t["metrics"]
    assert m["assumptions"]["timeframe"] == "15m"
    intr = t["diagnostics"]["intraday"]
    assert intr["trades_per_day"] == pytest.approx(0.5)  # 2영업일 1거래
    assert intr["avg_hold_bars"] == pytest.approx(1.0)
    assert intr["session_close_exits"] == 0


def test_daily_run_output_shape_unchanged():
    # D 런의 거래·가정에는 intraday 필드가 없다 — 골든 비트 동일의 관측면.
    ds = _FakeIntradayDS()
    df = run_backtest(
        BacktestParams(
            start_date=D1, end_date=D2, max_positions=1, take_profit_pct=9.99
        ),
        _FakeSubRunner(),
        ExecutionContext(data_source=ds),
    )
    t = df.iloc[0]
    assert "hold_bars" not in df.columns
    assert "timeframe" not in t["metrics"]["assumptions"]
    assert "intraday" not in t["diagnostics"]


def test_hold_bars_and_hold_days_are_mutually_exclusive():
    with pytest.raises(ValueError):
        BacktestParams(
            start_date=D1, end_date=D2, max_positions=1,
            timeframe="15m", hold_bars=2, hold_days=2,
        )


def test_daily_timeframe_rejects_hold_bars():
    with pytest.raises(ValueError):
        BacktestParams(
            start_date=D1, end_date=D2, max_positions=1, hold_bars=2,
        )


# ── S6 라이브에서 발견된 결함의 회귀 (2026-08-25) ───────────────────────────


class _BadLiquidationRunner(_FakeSubRunner):
    """청산 역할에 exit_price/exit_reason 없는 행을 내는 잘못된 배선 —
    실모델이 positions_source를 청산 포트에 직결해 실제로 만든 상황."""

    def has_role(self, role):
        return role == "청산"

    def run_role_at(self, role, reference_time, **kw):
        if role == "청산":
            class _R:
                terminal_node_ids = ["pos"]
                node_results = {
                    "pos": [{"ticker": "005930", "name": "삼성전자",
                             "avg_price": 100.0, "days_held": 1}]
                }

            return _R()
        return super().run_role_at(role, reference_time, **kw)


def test_liquidation_rows_without_exit_price_fail_with_guidance(open_15m):
    # 원시 KeyError('exit_price')가 아니라 배선 교정법이 담긴 에러여야 한다 —
    # 에러 텍스트 = AI self-heal 입력 (ADR 0013 통찰).
    with pytest.raises(Exception) as e:
        run_backtest(
            _params(),
            _BadLiquidationRunner(),
            ExecutionContext(data_source=_FakeIntradayDS()),
        )
    msg = str(e.value)
    assert "exit_price" in msg
    assert "liquidation_signal" in msg  # 무엇을 배선해야 하는지
    assert "청산" in msg


def test_intraday_rejects_silently_ignored_hold_days(open_15m):
    # 15m에서 hold_days(영업일)는 조용히 무시되던 결함 — 명시 거부로 교정.
    with pytest.raises(ValueError) as e:
        run_backtest(
            _params(take_profit_pct=None, hold_days=1),
            _FakeSubRunner(),
            ExecutionContext(data_source=_FakeIntradayDS()),
        )
    assert "hold_bars" in str(e.value)
