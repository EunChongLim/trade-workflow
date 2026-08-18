"""TradeNode(mode=백테스트) 단위 테스트 — 공유 sim 어댑터 시뮬레이션.

ADR 0005: BacktestNode는 삭제·일원화되어 백테스트 시뮬은 Trade 노드
``mode=백테스트``가 공유 규칙 엔진(``run_backtest``)을 구동한다. 본 스위트는
구 BacktestNode 회귀 스위트를 ``TradeNode(TradeParams(mode="백테스트", ..))``로
충실 이관한 것으로, 결과 기대값(assert)이 추출 전과 비트-동일임을 증명한다.

작업 단위 3a/3b의 시점 순회 + 진입/청산 규칙 + 거래내역 DataFrame 시나리오.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.library.trade import TradeNode, TradeParams
from swing_trader.nodes.sim_adapter import (
    _compute_diagnostics,
    _extract_score_cols,
    _weight_multiplier,
)


# ─────────────────────────────────────────────────────────────────────
# 헬퍼: fake DataSource + fake SubRunner
# ─────────────────────────────────────────────────────────────────────


class _FakeDataSource(DataSource):
    """시뮬레이션이 필요로 하는 ohlcv/business_days만 응답하는 fake."""

    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
        names: dict[str, str] | None = None,
    ):
        self._ohlcv = ohlcv if ohlcv is not None else pd.DataFrame()
        self._business_days = business_days or []
        self._names = names or {}

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        rows = [
            {"ticker": t, "name": self._names[t]} for t in tickers if t in self._names
        ]
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        return [d for d in self._business_days if start <= d <= end]


class _FakeSubRunner:
    """시점별 발굴 결과를 dict[date, list[dict]]로 받아 응답. ``roles``로 배선된
    역할을 시늉한다(기본 발굴만 — 인프라 전용 슬라이스: 퇴출/타점/청산 미배선).
    """

    def __init__(
        self,
        per_time_rows: dict[date, list[dict]],
        terminal_id: str = "terminal",
        roles: tuple[str, ...] = ("발굴",),
    ):
        self._per_time_rows = per_time_rows
        self._terminal_id = terminal_id
        self._roles = set(roles)
        self.calls: list[date] = []

    def has_role(self, role: str) -> bool:
        return role in self._roles

    def run_at(self, reference_time):
        from swing_trader.nodes import PipelineResult

        self.calls.append(reference_time)
        rows = self._per_time_rows.get(reference_time, [])
        return PipelineResult(
            node_results={self._terminal_id: rows},
            terminal_node_ids=[self._terminal_id],
        )

    def run_role_at(self, role, reference_time, *, watchlist=None, positions=None):
        from swing_trader.nodes import PipelineResult

        if role == "발굴":
            return self.run_at(reference_time)
        # 배선 안 된 역할(이번 슬라이스) — 빈 결과. 엔진이 has_role로 빈통과 처리.
        return PipelineResult(node_results={}, terminal_node_ids=[])


def _make_ohlcv(
    ticker: str, dates: list[date], opens: list[float], highs: list[float],
    lows: list[float], closes: list[float]
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": 1000,
            }
            for d, o, h, lo, c in zip(dates, opens, highs, lows, closes)
        ]
    )


# 그릴링 합의 net 수익률 스펙 — 구현(_net_return)과 독립 정의(스펙 검증용).
# 기본 비용: commission 0.00015(매수·매도), tax 0.0020(매도만).
def _net(entry: float, exit_: float, c: float = 0.00015, t: float = 0.0020) -> float:
    buy = entry * (1.0 + c)
    sell = exit_ * (1.0 - c - t)
    return (sell - buy) / buy


# ─────────────────────────────────────────────────────────────────────
# 메타데이터 (TradeNode/TradeParams 대상 — ADR 0005 일원화)
# ─────────────────────────────────────────────────────────────────────


def test_trade_metadata():
    assert TradeNode.type_name == "trade"
    assert TradeNode.display_name == "Trade"


def test_all_trade_params_have_korean_descriptions():
    """모든 Trade 파라미터에 한글 설명이 있어야 한다 (ParameterPanel 노출)."""
    schema = TradeParams.model_json_schema()
    props = schema["properties"]
    for key, prop in props.items():
        # nullable 필드는 anyOf로 감싸여도 description은 바깥에 있다
        desc = prop.get("description", "")
        assert desc, f"{key} 파라미터에 description 누락"
        assert any("가" <= ch <= "힣" for ch in desc), (
            f"{key} description이 한글이 아님: {desc!r}"
        )


def _date_format(prop: dict) -> str | None:
    """top-level 또는 anyOf 분기(Optional 필드) 어느 쪽이든 format을 찾는다.

    TradeParams의 start_date/end_date는 ``date | None``이라 pydantic v2가
    ``anyOf: [{format: date}, {null}]``로 감싼다 — 프론트 날짜 picker 근거는
    그 안에 있다.
    """
    if prop.get("format") is not None:
        return prop["format"]
    for branch in prop.get("anyOf", []):
        if branch.get("format") is not None:
            return branch["format"]
    return None


def test_date_params_emit_date_format_for_frontend_picker():
    """start_date/end_date는 JSON Schema에 format=date — 프론트가 날짜 선택
    입력(<input type=date>)으로 렌더하는 근거."""
    props = TradeParams.model_json_schema()["properties"]
    assert _date_format(props["start_date"]) == "date"
    assert _date_format(props["end_date"]) == "date"


# ─────────────────────────────────────────────────────────────────────
# TradeParams(mode=백테스트) 검증 — model_validator
# ─────────────────────────────────────────────────────────────────────


def test_capital_params_defaults_and_validation():
    # 미설정 기본: 자본금 None, 복리 True, 비용은 2026 시장 평균 기본값
    p = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=3,
        hold_days=5,
    )
    assert p.initial_capital is None
    assert p.compounding is True
    assert p.commission_pct == pytest.approx(0.00015)
    assert p.tax_pct == pytest.approx(0.0020)

    # 설정 시 양수만 허용
    ok = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=2,
        hold_days=5,
        initial_capital=10_000_000,
        compounding=False,
        commission_pct=0.0,
        tax_pct=0.0,
    )
    assert ok.initial_capital == 10_000_000
    assert ok.compounding is False
    with pytest.raises(Exception):
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 31),
            max_positions=2,
            hold_days=5,
            initial_capital=0,
        )
    with pytest.raises(Exception):
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 31),
            max_positions=2,
            hold_days=5,
            commission_pct=-0.1,
        )


def test_params_requires_at_least_one_exit_rule():
    with pytest.raises(Exception, match="청산 규칙 최소 1개"):
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 31),
            max_positions=3,
        )


def test_params_accepts_single_exit_rule():
    # 셋 중 하나만 있어도 OK
    TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=3,
        hold_days=5,
    )
    TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=3,
        stop_loss_pct=0.05,
    )
    TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=3,
        take_profit_pct=0.10,
    )


def test_params_limit_price_requires_entry_limit_pct():
    with pytest.raises(Exception, match="entry_limit_pct"):
        TradeParams(
            mode="백테스트",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 31),
            max_positions=3,
            hold_days=5,
            entry_rule="limit_price",
        )


def test_params_defaults():
    p = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
        max_positions=3,
        hold_days=5,
    )
    assert p.entry_rule == "next_day_open"
    assert p.entry_limit_pct is None
    assert p.stop_loss_pct is None
    assert p.take_profit_pct is None
    assert p.interval == 1
    assert p.sort_by_column is None


def test_run_meta_emits_node_progress_per_business_day():
    """백테스트가 business_days 루프마다 node_progress(일자 진행) 발행
    (ADR 0001 진행 표시 귀결). done=일 인덱스, total=len(business_days),
    label=현재 일자, unit='일'."""
    from swing_trader.nodes.progress import restore_sink, set_sink

    business_days = [
        date(2025, 1, 5),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    ]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))

    events: list[dict] = []
    prev = set_sink("bt", events.append, min_interval=0.0)
    try:
        TradeNode(params).run_meta(sub_runner, ctx)
    finally:
        restore_sink(prev)

    prog = [e for e in events if e["type"] == "node_progress"]
    assert prog, "백테스트가 일자 진행을 발행해야 함"
    assert all(e["node_id"] == "bt" for e in prog)
    assert all(e["total"] == len(business_days) for e in prog)
    assert all(e.get("unit") == "일" for e in prog)
    # done은 1..N 증가, 마지막은 전체 일수
    assert prog[-1]["done"] == len(business_days)
    assert [e["done"] for e in prog] == sorted(e["done"] for e in prog)
    # label에 현재 일자(ISO) 포함
    assert any("2025-01-08" in str(e.get("label", "")) for e in prog)


def test_return_pct_is_net_of_default_costs():
    """기본 비용(commission 0.00015 / tax 0.0020)이 거래 return_pct에 반영.

    1/5 발굴 → 1/6 시가 100 매수 → 1/8 종가 106 시간청산. gross=0.06이지만
    return_pct는 net = (106·(1−c−t) − 100·(1+c)) / (100·(1+c)).
    """
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    c, t = 0.00015, 0.0020
    expected = (106.0 * (1 - c - t) - 100.0 * (1 + c)) / (100.0 * (1 + c))
    assert out.iloc[0]["return_pct"] == pytest.approx(expected)
    assert out.iloc[0]["return_pct"] != pytest.approx(0.06)  # gross 아님


# ─────────────────────────────────────────────────────────────────────
# 시뮬레이션 — 청산 규칙별
# ─────────────────────────────────────────────────────────────────────


def test_hold_days_exit_at_close():
    """1월 5일에 발굴 → 1월 6일 시가 매수 → hold_days=2 → 1월 7일 종가 청산."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert len(out) == 1
    row = out.iloc[0]
    assert row["ticker"] == "005930"
    assert row["name"] == "삼성전자"
    assert row["entry_date"] == date(2025, 1, 6)
    assert row["entry_price"] == 100.0  # next_day_open
    # 1월 6일 매수 → 1월 7일 (보유 1일) → 1월 8일 종가 청산 (보유 2일)
    assert row["exit_date"] == date(2025, 1, 8)
    assert row["exit_price"] == 106.0  # 1월 8일 종가
    assert row["exit_reason"] == "time"
    assert row["hold_days"] == 2
    # return_pct는 기본 비용 차감 net (gross 0.06 아님)
    assert row["return_pct"] == pytest.approx(_net(100.0, 106.0))


def test_stop_loss_exit_when_low_breaches():
    """진입가 100, stop_loss_pct=0.05 → 95 이하 터치 시 95에 청산."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 98.0, 90.0],
        highs=[101.0, 99.0, 96.0],
        lows=[99.0, 93.0, 88.0],  # 1월 7일에 95 아래로 하락
        closes=[100.0, 94.0, 95.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=100,  # 멀리 두고 stop_loss만 트리거 확인
        stop_loss_pct=0.05,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["exit_reason"] == "stop_loss"
    assert row["exit_date"] == date(2025, 1, 7)
    assert row["exit_price"] == 95.0  # 정확히 stop 가격에 체결
    assert row["return_pct"] == pytest.approx(_net(100.0, 95.0))


def test_take_profit_exit_when_high_breaches():
    """진입가 100, take_profit_pct=0.10 → 110 이상 터치 시 110에 청산."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 105.0, 108.0],
        highs=[102.0, 108.0, 115.0],  # 1월 8일에 115 (110 돌파)
        lows=[99.0, 104.0, 107.0],
        closes=[101.0, 107.0, 113.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=100,
        take_profit_pct=0.10,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["exit_reason"] == "take_profit"
    assert row["exit_date"] == date(2025, 1, 8)
    assert row["exit_price"] == pytest.approx(110.0)
    assert row["return_pct"] == pytest.approx(_net(100.0, 110.0))


def test_first_trigger_priority_stop_then_take_then_time():
    """stop_loss와 take_profit이 같은 날 둘 다 터치 시 stop_loss 우선 (보수적)."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    # 1월 7일 low=92(stop 95↓), high=115(take 110↑) — 같은 캔들에 둘 다 터치
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 100.0],
        highs=[102.0, 115.0],
        lows=[99.0, 92.0],
        closes=[100.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=1,
        hold_days=100,
        stop_loss_pct=0.05,
        take_profit_pct=0.10,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)
    assert out.iloc[0]["exit_reason"] == "stop_loss"


# ─────────────────────────────────────────────────────────────────────
# 진입 규칙
# ─────────────────────────────────────────────────────────────────────


def test_entry_rule_next_day_close():
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 105.0, 110.0],
        highs=[103.0, 108.0, 113.0],
        lows=[99.0, 104.0, 109.0],
        closes=[102.0, 107.0, 112.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
        entry_rule="next_day_close",
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["entry_price"] == 102.0  # 1월 6일 종가


def test_entry_rule_limit_price_fills_when_low_below_limit():
    """limit_price = next_day_open * (1 + entry_limit_pct). 음수면 디스카운트, 양수면 프리미엄.
    체결 조건: low <= limit이면 limit 가격에 체결."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    # 1월 6일 open=100, low=97 → 1% 디스카운트 가격 99에 체결
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 100.0, 100.0],
        highs=[102.0, 105.0, 108.0],
        lows=[97.0, 99.0, 99.0],
        closes=[100.0, 102.0, 105.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=10,
        entry_rule="limit_price",
        entry_limit_pct=-0.01,  # -1%
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["entry_price"] == pytest.approx(99.0)  # 100 * 0.99


def test_entry_rule_limit_price_skips_when_not_filled():
    """limit이 low보다 낮으면 미체결 → 거래 없음."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 100.0],
        highs=[102.0, 105.0],
        lows=[99.5, 99.0],  # low가 99.5 — 디스카운트 -2%(=98)보다 높음
        closes=[101.0, 104.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=1,
        hold_days=10,
        entry_rule="limit_price",
        entry_limit_pct=-0.02,  # 98원 limit
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert len(out) == 0  # 거래 없음


# ─────────────────────────────────────────────────────────────────────
# max_positions / 정렬 / 시점 순회
# ─────────────────────────────────────────────────────────────────────


def test_sort_by_column_picks_top_n():
    """score_x 내림차순 상위 max_positions만 매수."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = pd.concat(
        [
            _make_ohlcv("A", [date(2025, 1, 6), date(2025, 1, 7)], [100.0, 105.0], [105.0, 110.0], [99.0, 104.0], [104.0, 108.0]),
            _make_ohlcv("B", [date(2025, 1, 6), date(2025, 1, 7)], [200.0, 210.0], [205.0, 215.0], [199.0, 209.0], [204.0, 213.0]),
            _make_ohlcv("C", [date(2025, 1, 6), date(2025, 1, 7)], [50.0, 52.0], [52.0, 54.0], [49.0, 51.0], [51.0, 53.0]),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv,
        business_days=business_days,
        names={"A": "A주", "B": "B주", "C": "C주"},
    )
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 5): [
                {"ticker": "A", "score_x": 50.0},
                {"ticker": "B", "score_x": 90.0},
                {"ticker": "C", "score_x": 70.0},
            ]
        }
    )

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=2,
        hold_days=1,
        sort_by_column="score_x",
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    # B(90), C(70) 매수. A(50)는 skip.
    assert set(out["ticker"]) == {"B", "C"}


def test_no_sort_uses_row_order():
    """sort_by_column=None이면 행 순서 그대로."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = pd.concat(
        [
            _make_ohlcv("A", [date(2025, 1, 6), date(2025, 1, 7)], [100.0]*2, [105.0]*2, [99.0]*2, [104.0]*2),
            _make_ohlcv("B", [date(2025, 1, 6), date(2025, 1, 7)], [100.0]*2, [105.0]*2, [99.0]*2, [104.0]*2),
            _make_ohlcv("C", [date(2025, 1, 6), date(2025, 1, 7)], [100.0]*2, [105.0]*2, [99.0]*2, [104.0]*2),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A", "B": "B", "C": "C"})
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}]}
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    # 행 순서 A, B 상위 2개
    assert set(out["ticker"]) == {"A", "B"}


# ─────────────────────────────────────────────────────────────────────
# 비중 (sizing) — 변동성 반비례 배율 (ADR 0008 슬라이스 4)
# ─────────────────────────────────────────────────────────────────────


def test_carry_cols_include_weight_for_sizing():
    """발굴→watchlist→pending 운반은 score_* 뿐 아니라 weight_*(비중 배율)도 나른다."""
    row = {
        "ticker": "A", "name": "에이",
        "score_rel_strength": 0.3, "weight_size": 1.5, "other": 99,
    }
    carried = _extract_score_cols(row)
    assert carried == {"score_rel_strength": 0.3, "weight_size": 1.5}


def test_weight_multiplier_combines_size_and_regime():
    """여러 weight_*(발굴 size + 타점 regime)가 곱해져 최종 배율 = size×regime.

    시황 구간 배율(weight_regime)이 변동성 배율(weight_size)과 *곱*해진다 —
    엔진이 균등몫에 한 번에 적용 (ADR 0008 슬라이스 7).
    """
    assert _weight_multiplier(
        {"weight_size": 1.5, "weight_regime": 0.8}
    ) == pytest.approx(1.2)


def test_weight_multiplier_backward_compat_size_only():
    """weight_regime 없으면 weight_size만 (후방호환 — 미배선 spec, 비트 동일)."""
    assert _weight_multiplier({"weight_size": 1.5}) == pytest.approx(1.5)
    assert _weight_multiplier({}) == pytest.approx(1.0)


def test_weight_multiplier_skips_nan_and_nonpositive():
    """NaN·비양수 weight_*는 1.0 폴백(그 항목만 무시) — 데이터 부족 안전."""
    assert _weight_multiplier(
        {"weight_size": 1.5, "weight_regime": float("nan")}
    ) == pytest.approx(1.5)
    assert _weight_multiplier(
        {"weight_size": 2.0, "weight_regime": 0.0}
    ) == pytest.approx(2.0)


def test_size_weight_multiplier_scales_entry_shares():
    """발굴 weight_size가 진입 수량에 배율로 반영 (3:1) — 운반+곱 end-to-end.

    A(배율 1.5)·B(배율 0.5) 동일 가격. base_alloc=10,000,000/2=5,000,000, 단가 10,000.
    A: ×1.5=7,500,000→750주, B: ×0.5=2,500,000→250주 (현금 10M 충분, 합 10M).
    """
    business_days = [date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    px_days = [date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = pd.concat(
        [
            _make_ohlcv("A", px_days, [10000.0] * 2, [10100.0] * 2, [9900.0] * 2, [10000.0] * 2),
            _make_ohlcv("B", px_days, [10000.0] * 2, [10100.0] * 2, [9900.0] * 2, [10000.0] * 2),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A", "B": "B"})
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 3): [
                {"ticker": "A", "weight_size": 1.5},
                {"ticker": "B", "weight_size": 0.5},
            ]
        }
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 3),
        end_date=date(2025, 1, 8),
        max_positions=2,
        hold_days=1,
        initial_capital=10_000_000,
        compounding=False,
        commission_pct=0.0,
        tax_pct=0.0,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 3))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    shares = dict(zip(out["ticker"], out["shares"]))
    assert shares["A"] == 750
    assert shares["B"] == 250


def test_account_breaker_liquidates_when_loss_exceeds_account_pct():
    """한 종목 평가손실 ≥ 계좌 10% → 종가 청산 account_block (계좌 차단기, 종가 MTM).

    max_positions=1 전액 집중. 진입 10,000 → 100주. 1/7 종가 8,800 → 손실 120,000.
    계좌 equity = cash(0) + 100×8,800 = 880,000. 120,000/880,000 ≈ 0.136 ≥ 0.10 → 청산.
    """
    business_days = [date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = _make_ohlcv(
        "A", [date(2025, 1, 6), date(2025, 1, 7)],
        opens=[10000.0, 8800.0], highs=[10100.0, 8900.0],
        lows=[9900.0, 8700.0], closes=[10000.0, 8800.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A"})
    sub_runner = _FakeSubRunner({date(2025, 1, 3): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 3),
        end_date=date(2025, 1, 7),
        max_positions=1,
        hold_days=10,  # 시간 청산은 안 닿게 — 차단기만 검증
        account_stop_pct=0.10,
        initial_capital=1_000_000,
        compounding=False,
        commission_pct=0.0,
        tax_pct=0.0,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 3))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert out.iloc[0]["exit_reason"] == "account_block"
    assert out.iloc[0]["exit_date"] == date(2025, 1, 7)
    assert out.iloc[0]["exit_price"] == pytest.approx(8800.0)  # 종가 청산


def test_account_breaker_does_not_trigger_below_threshold():
    """손실이 계좌 10% 미만이면 차단기 미발동 — 정상 보유(여기선 데이터끝 청산)."""
    business_days = [date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = _make_ohlcv(
        "A", [date(2025, 1, 6), date(2025, 1, 7)],
        opens=[10000.0, 9700.0], highs=[10100.0, 9800.0],
        lows=[9900.0, 9600.0], closes=[10000.0, 9700.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A"})
    sub_runner = _FakeSubRunner({date(2025, 1, 3): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 3),
        end_date=date(2025, 1, 7),
        max_positions=1,
        hold_days=10,
        account_stop_pct=0.10,
        initial_capital=1_000_000,
        compounding=False,
        commission_pct=0.0,
        tax_pct=0.0,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 3))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    # 손실 30,000 / equity 970,000 ≈ 0.031 < 0.10 → 차단기 미발동 → 데이터끝 청산
    assert out.iloc[0]["exit_reason"] == "end_of_data"


def test_max_positions_full_skips_new_discoveries():
    """t1에 B,C 매수(보유 중) → t2에 D 발굴되어도 max=2 가득이라 skip."""
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7),
        date(2025, 1, 8), date(2025, 1, 9), date(2025, 1, 12),
    ]
    # B/C는 1/6 매수, 1/12에 hold_days=5로 청산. D는 1/8 시점에 발굴되지만 풀 가득.
    ohlcv = pd.concat(
        [
            _make_ohlcv("B", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9), date(2025, 1, 12)],
                        [100.0]*5, [101.0]*5, [99.0]*5, [100.0]*5),
            _make_ohlcv("C", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9), date(2025, 1, 12)],
                        [100.0]*5, [101.0]*5, [99.0]*5, [100.0]*5),
            _make_ohlcv("D", [date(2025, 1, 9), date(2025, 1, 12)],
                        [100.0]*2, [101.0]*2, [99.0]*2, [100.0]*2),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"B": "B", "C": "C", "D": "D"})
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 5): [{"ticker": "B"}, {"ticker": "C"}],
            date(2025, 1, 8): [{"ticker": "D"}],
        }
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 12),
        max_positions=2,
        hold_days=5,
        interval=3,  # 1/5, 1/8 두 시점
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    # B, C만 거래됨. D는 skip
    assert set(out["ticker"]) == {"B", "C"}


# ─────────────────────────────────────────────────────────────────────
# watchlist 이월 (ADR 0008 슬라이스 1)
# ─────────────────────────────────────────────────────────────────────


def test_watchlist_retains_overflow_until_slot_frees():
    """max_positions 초과 발굴분이 watchlist에 잔류하다 슬롯이 나면 진입한다.

    1/5에 A(score 90)·B(score 10) 발굴, max=1 → A 먼저 진입, B는 watchlist 잔류.
    A가 1/8 시간청산되면 슬롯이 나서 B가 1/9 진입한다. 04 폐기 모델이면 B는
    발굴 시점에 버려져 영영 거래되지 않으므로, B의 진입이 watchlist 이월의 증거.
    """
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8),
        date(2025, 1, 9), date(2025, 1, 10), date(2025, 1, 13),
    ]
    ohlcv = pd.concat(
        [
            _make_ohlcv(
                "A", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                [100.0, 102.0, 104.0], [103.0, 105.0, 107.0],
                [99.0, 101.0, 103.0], [101.0, 103.0, 106.0],
            ),
            _make_ohlcv(
                "B", [date(2025, 1, 9), date(2025, 1, 10), date(2025, 1, 13)],
                [200.0, 202.0, 204.0], [203.0, 205.0, 207.0],
                [199.0, 201.0, 203.0], [201.0, 203.0, 206.0],
            ),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A", "B": "B"})
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A", "score_x": 90.0}, {"ticker": "B", "score_x": 10.0}]}
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 13),
        max_positions=1,
        hold_days=2,
        sort_by_column="score_x",
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert set(out["ticker"]) == {"A", "B"}  # B가 잔류 후 진입 (이월 증거)
    by = out.set_index("ticker")
    assert by.loc["A", "entry_date"] == date(2025, 1, 6)
    assert by.loc["B", "entry_date"] == date(2025, 1, 9)  # A 청산(1/8) 후 슬롯


def test_timing_role_injects_watchlist_and_filters_pullback():
    """타점 역할 배선 시 watchlist가 주입되어 WatchlistSource가 방출하고
    PriceVsMA(단기선 below)가 눌림(단기선 아래) 종목만 통과 → 진입한다.

    발굴이 3종목을 watchlist에 등록하지만, 타점 sub-pipeline의 단기선 되돌림
    필터가 000660(하락=5일선 아래)만 통과시킨다. 주입이 안 되면 WatchlistSource가
    빈 DataFrame을 내 진입 0 (RED). ADR 0008 슬라이스 2 주입 메커니즘.
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.library.filters import PriceVsMovingAverageFilterNode
    from swing_trader.nodes.library.sources import WatchlistSourceNode
    from swing_trader.nodes.registry import clear_registry, register_node

    from .._dummies import DummySource

    bdays = [
        date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6),
        date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9),
    ]
    up = ([100, 101, 102, 103, 110, 111], [101, 102, 103, 104, 112, 112],
          [99, 100, 101, 102, 109, 110], [100, 101, 102, 103, 110, 110])
    down = ([110, 108, 106, 104, 100, 100], [111, 109, 107, 105, 101, 101],
            [109, 107, 105, 103, 99, 99], [110, 108, 106, 104, 100, 100])
    ohlcv = pd.concat(
        [
            _make_ohlcv("005930", bdays, *up),    # 상승 → 5일선 위(눌림 아님)
            _make_ohlcv("000660", bdays, *down),  # 하락 → 5일선 아래(눌림)
            _make_ohlcv("035420", bdays, *up),    # 상승
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=bdays,
        names={"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"},
    )

    clear_registry()
    for n in (DummySource, WatchlistSourceNode, PriceVsMovingAverageFilterNode, TradeNode):
        register_node(n)
    try:
        spec = PipelineSpec(
            nodes=[
                NodeSpec(id="disc", type="dummy_source"),
                NodeSpec(id="wl", type="watchlist_source"),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 5, "direction": "below"},
                ),
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2025-01-08",
                        "end_date": "2025-01-09",
                        "max_positions": 3,
                        "hold_days": 5,
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="disc", target="trade"),  # 발굴 포트
                EdgeSpec(source="wl", target="pullback"),
                EdgeSpec(source="pullback", target="trade", target_port="타점"),
            ],
            reference_time=date(2025, 1, 8),
        )
        result = Pipeline(spec).run(
            ExecutionContext(data_source=ds, reference_time=date(2025, 1, 8))
        )
    finally:
        clear_registry()

    rows = result.node_results["trade"]
    assert {r["ticker"] for r in rows} == {"000660"}  # 눌림만 진입


def test_timing_ma_survival_blocks_below_ma():
    """타점에 '종가 > ma(생존)' 필터를 AND로 넣으면, ma 아래로 떨어진 종목은
    발굴이 재등록해도 진입 차단 — 20일선 생존 필터 + 퇴출/발굴 충돌 무력화
    (1차 패치 1순위, SK텔레콤 케이스).

    005930=ma 아래(생존 차단), 000660=ma 위+단기선 아래(눌림 진입),
    035420=단기선 위(눌림 아님). survive 노드를 빼면 005930도 단기선 아래라
    진입됨(=기존 버그) → survive가 그걸 막는다.
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.library.filters import PriceVsMovingAverageFilterNode
    from swing_trader.nodes.library.sources import WatchlistSourceNode
    from swing_trader.nodes.registry import clear_registry, register_node

    from .._dummies import DummySource

    bdays = [date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9)]

    def mk(tk, closes):
        return _make_ohlcv(
            tk, bdays, closes,
            [c + 1 for c in closes], [c - 1 for c in closes], closes,
        )

    # 신호일 = 1/8 (closes[0:5]로 ma 판정), 진입 = 1/9
    ohlcv = pd.concat(
        [
            mk("005930", [120, 114, 108, 102, 96, 96]),    # ma5=108, 종가96<108 → 생존 차단
            mk("000660", [100, 108, 116, 124, 118, 119]),  # ma5=113.2<118, ma3=119.3>118 → 진입
            mk("035420", [100, 108, 116, 124, 126, 127]),  # ma3=122<126 → 눌림 아님
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=bdays,
        names={"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"},
    )
    clear_registry()
    for n in (DummySource, WatchlistSourceNode, PriceVsMovingAverageFilterNode, TradeNode):
        register_node(n)
    try:
        spec = PipelineSpec(
            nodes=[
                NodeSpec(id="disc", type="dummy_source"),
                NodeSpec(id="wl", type="watchlist_source"),
                NodeSpec(
                    id="survive", type="price_vs_ma_filter",
                    params={"ma_period": 5, "direction": "above"},
                ),
                NodeSpec(
                    id="pullback", type="price_vs_ma_filter",
                    params={"ma_period": 3, "direction": "below"},
                ),
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트", "start_date": "2025-01-08",
                        "end_date": "2025-01-09", "max_positions": 3, "hold_days": 5,
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="disc", target="trade"),
                EdgeSpec(source="wl", target="survive"),
                EdgeSpec(source="survive", target="pullback"),
                EdgeSpec(source="pullback", target="trade", target_port="타점"),
            ],
            reference_time=date(2025, 1, 8),
        )
        result = Pipeline(spec).run(
            ExecutionContext(data_source=ds, reference_time=date(2025, 1, 8))
        )
    finally:
        clear_registry()

    entered = {r["ticker"] for r in result.node_results["trade"]}
    assert "005930" not in entered  # ma5 아래 = 생존 필터 차단 (핵심)
    assert "000660" in entered      # ma5 위 + ma3 아래 눌림 = 진입
    assert "035420" not in entered  # ma3 위 = 눌림 아님


def _readd_scenario(block_flag):
    """당일 퇴출→발굴 재등록→타점 충돌 시나리오. 진입 ticker set 반환 (20-A).

    000660: 1/9(신호) 타점 미충족으로 watchlist 잔류 → 1/10(신호) 퇴출(ma5 below)
    + 발굴 재등록 + 타점(ma3 below) → 1/13 진입(entry). block_flag로 같은 날
    재등록/매수 차단 여부를 검증. 005930·035420은 상승이라 타점 미충족(매수 안 됨).
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.library.filters import PriceVsMovingAverageFilterNode
    from swing_trader.nodes.library.sources import WatchlistSourceNode
    from swing_trader.nodes.registry import clear_registry, register_node

    from .._dummies import DummySource

    bdays = [date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10, 13)]

    def mk(tk, closes):
        return _make_ohlcv(tk, bdays, closes,
                           [c + 1 for c in closes], [c - 1 for c in closes], closes)

    ohlcv = pd.concat([
        mk("000660", [100, 102, 104, 106, 108, 107, 95, 95]),   # 1/10 급락 → 퇴출+타점
        mk("005930", [100, 102, 104, 106, 108, 110, 112, 114]),  # 상승 → 타점 미충족
        mk("035420", [100, 102, 104, 106, 108, 110, 112, 114]),
    ], ignore_index=True)
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=bdays,
                         names={"000660": "SK하이닉스", "005930": "삼성전자", "035420": "NAVER"})

    clear_registry()
    for n in (DummySource, WatchlistSourceNode, PriceVsMovingAverageFilterNode, TradeNode):
        register_node(n)
    try:
        spec = PipelineSpec(
            nodes=[
                NodeSpec(id="disc", type="dummy_source"),
                NodeSpec(id="wl_e", type="watchlist_source"),
                NodeSpec(id="exit5", type="price_vs_ma_filter",
                         params={"ma_period": 5, "direction": "below"}),
                NodeSpec(id="wl_t", type="watchlist_source"),
                NodeSpec(id="time3", type="price_vs_ma_filter",
                         params={"ma_period": 3, "direction": "below"}),
                NodeSpec(id="trade", type="trade", params={
                    "mode": "백테스트", "start_date": "2025-01-09", "end_date": "2025-01-13",
                    "max_positions": 3, "hold_days": 5, "block_readd_same_day": block_flag}),
            ],
            edges=[
                EdgeSpec(source="disc", target="trade"),
                EdgeSpec(source="wl_e", target="exit5"),
                EdgeSpec(source="exit5", target="trade", target_port="퇴출"),
                EdgeSpec(source="wl_t", target="time3"),
                EdgeSpec(source="time3", target="trade", target_port="타점"),
            ],
            reference_time=date(2025, 1, 13),
        )
        res = Pipeline(spec).run(
            ExecutionContext(data_source=ds, reference_time=date(2025, 1, 13))
        )
    finally:
        clear_registry()
    return {r["ticker"] for r in res.node_results["trade"]}


def test_block_readd_same_day_prevents_rebuy():
    # 20-A on: 당일 퇴출 종목이 발굴 재등록돼도 같은 날 매수 안 됨 (처리순서 버그 차단)
    assert "000660" not in _readd_scenario(True)


def test_block_readd_off_matches_buggy_baseline():
    # 20-A off(기본): 기존 동작 — 당일 재등록→매수 발생 (baseline 보존 regression)
    assert "000660" in _readd_scenario(False)


def test_exit_role_removes_from_watchlist():
    """퇴출 역할 통과(추세 이탈) 종목이 watchlist에서 제거돼, 슬롯이 나도
    진입되지 않는다. max=2라 035420은 발굴 당일 진입 못 하고 watchlist에 잔류,
    그 사이 단기선 아래로 이탈해 퇴출된다 → 005930·000660 청산으로 슬롯이 나도
    미진입. 퇴출 단계가 없으면(슬라이스 1) 035420이 슬롯 충원으로 진입됨(RED).
    ADR 0008 슬라이스 2.
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.library.filters import PriceVsMovingAverageFilterNode
    from swing_trader.nodes.library.sources import WatchlistSourceNode
    from swing_trader.nodes.registry import clear_registry, register_node

    from .._dummies import DummySource

    bdays = [date(2025, 1, d) for d in (2, 3, 6, 7, 8, 9, 10)]
    up = (
        [100, 101, 102, 103, 104, 105, 106],
        [102, 103, 104, 105, 106, 107, 108],
        [98, 99, 100, 101, 102, 103, 104],
        [100, 101, 102, 103, 104, 105, 106],
    )
    down = (
        [110, 108, 106, 104, 102, 100, 98],
        [111, 109, 107, 105, 103, 101, 99],
        [109, 107, 105, 103, 101, 99, 97],
        [110, 108, 106, 104, 102, 100, 98],
    )
    ohlcv = pd.concat(
        [
            _make_ohlcv("005930", bdays, *up),    # 진입 → 청산
            _make_ohlcv("000660", bdays, *up),    # 진입 → 청산
            _make_ohlcv("035420", bdays, *down),  # watchlist 잔류 중 이탈 → 퇴출
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=bdays,
        names={"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"},
    )

    clear_registry()
    for n in (DummySource, WatchlistSourceNode, PriceVsMovingAverageFilterNode, TradeNode):
        register_node(n)
    try:
        spec = PipelineSpec(
            nodes=[
                NodeSpec(id="disc", type="dummy_source"),
                NodeSpec(id="wl_exit", type="watchlist_source"),
                NodeSpec(
                    id="exit_filter", type="price_vs_ma_filter",
                    params={"ma_period": 3, "direction": "below"},
                ),
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2025-01-02",
                        # 창은 캘린더 끝까지(창 밖 매매 금지) + interval로 발굴 1회 고정
                        "end_date": "2025-01-10",
                        "interval": 99,
                        "max_positions": 2,
                        "hold_days": 1,
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="disc", target="trade"),  # 발굴 포트
                EdgeSpec(source="wl_exit", target="exit_filter"),
                EdgeSpec(source="exit_filter", target="trade", target_port="퇴출"),
            ],
            reference_time=date(2025, 1, 2),
        )
        result = Pipeline(spec).run(
            ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
        )
    finally:
        clear_registry()

    rows = result.node_results["trade"]
    assert {r["ticker"] for r in rows} == {"005930", "000660"}  # 035420 퇴출돼 미진입


def test_liquidation_role_triggers_stop_loss():
    """청산 역할 배선 시 청산 노드가 손절을 트리거(체결가=stop 임계가). Trade의
    hold_days(폴백)는 무시되고 청산 노드가 우선 — 미배선이면 hold_days=100으로
    데이터 끝까지 안 팔려 end_of_data가 됨(RED). ADR 0008 슬라이스 3.
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.library.liquidation import LiquidationSignalNode
    from swing_trader.nodes.library.sources import PositionsSourceNode
    from swing_trader.nodes.registry import clear_registry, register_node

    from .._dummies import DummySource

    bdays = [date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7)]
    flat = ([100.0] * 4, [101.0] * 4, [99.0] * 4, [100.0] * 4)
    drop = (
        [100.0, 100.0, 98.0, 98.0],
        [101.0, 101.0, 99.0, 99.0],
        [99.0, 99.0, 93.0, 93.0],  # 1/6 저가 93 < 손절 95
        [100.0, 100.0, 95.0, 95.0],
    )
    ohlcv = pd.concat(
        [
            _make_ohlcv("005930", bdays, *drop),  # 손절 트리거
            _make_ohlcv("000660", bdays, *flat),  # 보합 → 미청산
            _make_ohlcv("035420", bdays, *flat),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=bdays,
        names={"005930": "삼성", "000660": "SK", "035420": "NAVER"},
    )

    clear_registry()
    for n in (DummySource, PositionsSourceNode, LiquidationSignalNode, TradeNode):
        register_node(n)
    try:
        spec = PipelineSpec(
            nodes=[
                NodeSpec(id="disc", type="dummy_source"),
                NodeSpec(id="pos", type="positions_source"),
                NodeSpec(
                    id="liq", type="liquidation_signal",
                    params={"stop_loss_pct": 0.05},
                ),
                NodeSpec(
                    id="trade", type="trade",
                    params={
                        "mode": "백테스트",
                        "start_date": "2025-01-02",
                        "end_date": "2025-01-07",
                        "interval": 99,
                        "max_positions": 3,
                        "hold_days": 100,
                    },
                ),
            ],
            edges=[
                EdgeSpec(source="disc", target="trade"),  # 발굴
                EdgeSpec(source="pos", target="liq"),
                EdgeSpec(source="liq", target="trade", target_port="청산"),
            ],
            reference_time=date(2025, 1, 2),
        )
        result = Pipeline(spec).run(
            ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))
        )
    finally:
        clear_registry()

    by = {r["ticker"]: r for r in result.node_results["trade"]}
    assert by["005930"]["exit_reason"] == "stop_loss"
    assert by["005930"]["exit_price"] == 95.0  # 진입 100 × (1 − 0.05), 갭 아닌 장중 터치


def test_interval_visits_every_n_business_days():
    """interval=2 → 영업일 캘린더 2일 간격으로만 sub-pipeline 실행."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)]
    ohlcv = pd.DataFrame()  # 발굴 결과 비어서 거래 없음 — 시점 호출 횟수만 확인
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days)
    sub_runner = _FakeSubRunner({})

    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 9),
        max_positions=1,
        hold_days=1,
        interval=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    TradeNode(params).run_meta(sub_runner, ctx)

    # 1/5, 1/7, 1/9 — 3개
    assert sub_runner.calls == [date(2025, 1, 5), date(2025, 1, 7), date(2025, 1, 9)]


# ─────────────────────────────────────────────────────────────────────
# 거래내역 DataFrame — score_* 컬럼 보존
# ─────────────────────────────────────────────────────────────────────


def test_trades_include_entry_score_columns():
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 110.0],
        highs=[102.0, 115.0],
        lows=[99.0, 109.0],
        closes=[101.0, 113.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A", "score_volume": 87.5, "score_momentum": 65.2}]}
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=1,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["score_volume"] == 87.5
    assert row["score_momentum"] == 65.2


def test_empty_discovery_at_visit_yields_no_trade():
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=business_days)
    sub_runner = _FakeSubRunner({date(2025, 1, 5): []})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    # 빈 거래내역 — DataFrame은 비어있고 기본 컬럼만 갖춤
    assert len(out) == 0
    expected_cols = {"ticker", "name", "entry_date", "entry_price", "exit_date",
                     "exit_price", "hold_days", "return_pct", "exit_reason"}
    assert expected_cols.issubset(set(out.columns))


# ─────────────────────────────────────────────────────────────────────
# 진단 계측 (diagnostics) — exit 분포·손익비·분기분해·funnel.
# 목적: 성과(metrics)와 분리된 별도 nested 컬럼으로, "본전/손실"의 원인을
# 진입량 병목(발굴/타점/슬롯) vs 진입품질 병목(손익)으로 가른다.
# ─────────────────────────────────────────────────────────────────────


def test_diagnostics_exit_breakdown_counts_and_avg_return():
    """exit_reason별 거래 수 + 평균 수익률 — 손절 과다/익절 부족 진단."""
    trades = [
        {"exit_reason": "take_profit", "return_pct": 0.05,
         "entry_date": date(2024, 1, 10), "hold_days": 3},
        {"exit_reason": "take_profit", "return_pct": 0.03,
         "entry_date": date(2024, 2, 10), "hold_days": 2},
        {"exit_reason": "stop_loss", "return_pct": -0.03,
         "entry_date": date(2024, 3, 10), "hold_days": 1},
    ]
    diag = _compute_diagnostics(trades)
    eb = diag["exit_breakdown"]
    assert eb["take_profit"]["count"] == 2
    assert eb["take_profit"]["avg_return"] == pytest.approx(0.04)
    assert eb["stop_loss"]["count"] == 1
    assert eb["stop_loss"]["avg_return"] == pytest.approx(-0.03)


def test_diagnostics_payoff_separates_wins_and_losses():
    """손익비 — 익절/손절 건수·평균%, payoff ratio. 책 손익비(2~5% 익절) 검증."""
    trades = [
        {"exit_reason": "take_profit", "return_pct": 0.05,
         "entry_date": date(2024, 1, 10), "hold_days": 3},
        {"exit_reason": "take_profit", "return_pct": 0.03,
         "entry_date": date(2024, 2, 10), "hold_days": 2},
        {"exit_reason": "stop_loss", "return_pct": -0.04,
         "entry_date": date(2024, 3, 10), "hold_days": 1},
    ]
    p = _compute_diagnostics(trades)["payoff"]
    assert p["win_count"] == 2
    assert p["loss_count"] == 1
    assert p["avg_win_pct"] == pytest.approx(0.04)
    assert p["avg_loss_pct"] == pytest.approx(-0.04)
    # payoff ratio = avg_win / |avg_loss|
    assert p["payoff_ratio"] == pytest.approx(1.0)


def test_diagnostics_quarter_breakdown_buckets_by_entry_quarter():
    """분기별 분해 — 진입일 기준 분기 버킷의 거래수·평균수익. 국면 의존성 진단."""
    trades = [
        {"exit_reason": "take_profit", "return_pct": 0.05,
         "entry_date": date(2023, 2, 10), "hold_days": 3},   # 2023Q1
        {"exit_reason": "stop_loss", "return_pct": -0.03,
         "entry_date": date(2023, 3, 20), "hold_days": 1},   # 2023Q1
        {"exit_reason": "take_profit", "return_pct": 0.04,
         "entry_date": date(2024, 8, 5), "hold_days": 2},    # 2024Q3
    ]
    qb = _compute_diagnostics(trades)["quarter_breakdown"]
    assert qb["2023Q1"]["trade_count"] == 2
    assert qb["2023Q1"]["avg_return"] == pytest.approx(0.01)  # (0.05−0.03)/2
    assert qb["2024Q3"]["trade_count"] == 1
    assert qb["2024Q3"]["avg_return"] == pytest.approx(0.04)


def test_diagnostics_attached_to_each_trade_row():
    """run_meta 결과 각 행에 diagnostics nested 컬럼 부착 (metrics와 동형)."""
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7),
        date(2025, 1, 8), date(2025, 1, 9),
    ]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 100.0, 100.0, 100.0],
        highs=[105.0, 105.0, 105.0, 105.0],
        lows=[99.0, 99.0, 99.0, 99.0],
        closes=[100.0, 110.0, 100.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 9),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert "diagnostics" in out.columns
    diag = out.iloc[0]["diagnostics"]
    assert set(diag.keys()) >= {"exit_breakdown", "payoff", "quarter_breakdown"}
    # 1거래(hold_days=1 시간청산) → exit_breakdown에 time 1건
    assert diag["exit_breakdown"]["time"]["count"] == 1


def test_diagnostics_funnel_counts_discover_timing_and_entry():
    """funnel — 발굴/타점 통과 연인원·슬롯부족·진입수를 엔진이 누적 (진입량 병목).

    1/5에 A 1종목 발굴 → 타점(미배선=빈통과) 통과 → 1/6 진입 → 1/7 시간청산.
    발굴 1회 1종목, 타점 통과 1, 진입 1, 슬롯은 안 막힘(max 2).
    """
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7),
        date(2025, 1, 8), date(2025, 1, 9),
    ]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 100.0, 100.0, 100.0],
        highs=[105.0, 105.0, 105.0, 105.0],
        lows=[99.0, 99.0, 99.0, 99.0],
        closes=[100.0, 110.0, 100.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 9),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    f = out.iloc[0]["diagnostics"]["funnel"]
    assert f["discover_passes_total"] == 1
    assert f["timing_passes_total"] == 1
    assert f["entry_count"] == 1
    assert f["slot_blocked_days"] == 0


def test_metrics_attached_to_each_trade_row():
    """N건 거래 시 모든 행에 metrics nested + equity_curve nested 컬럼 부착."""
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7),
        date(2025, 1, 8), date(2025, 1, 9),
    ]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 100.0, 100.0, 100.0],
        highs=[105.0, 105.0, 105.0, 105.0],
        lows=[99.0, 99.0, 99.0, 99.0],
        closes=[100.0, 110.0, 100.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 9),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert "metrics" in out.columns
    assert "equity_curve" in out.columns
    metrics = out.iloc[0]["metrics"]
    assert set(metrics.keys()) >= {
        "total_return", "max_drawdown", "win_rate", "sharpe_ratio",
        "trade_count", "avg_return", "avg_hold_days",
    }
    assert metrics["trade_count"] == 1
    # net(+10% gross) > 0 → win_rate 1.0 유지
    assert metrics["win_rate"] == pytest.approx(1.0)
    assert metrics["avg_return"] == pytest.approx(_net(100.0, 110.0))
    # total_return = net / max_positions(2) (균등 분할 가정)
    assert metrics["total_return"] == pytest.approx(_net(100.0, 110.0) / 2)


def test_realized_curve_metrics_record_each_trade_exit_in_order():
    """레거시 실현 곡선(slot_return_approx·realized_max_drawdown)은 청산일
    오름차순 산술합. headline은 일별 MTM으로 옮겼지만 옛 숫자는 개명 보존
    (.scratch/product-benchmark/issues/01 C)."""
    business_days = [date(2025, 1, 5)] + [date(2025, 1, d) for d in range(6, 16)]
    # A: 1/6 매수(open 100), 1/7 take_profit 110 청산 (+10%)
    # B: 1/6 매수(open 100), 1/8 stop_loss 85 청산 (-15%) — 1/7 low=89는 안 터치
    ohlcv = pd.concat(
        [
            _make_ohlcv("A", [date(2025, 1, 6), date(2025, 1, 7)],
                        [100.0, 105.0], [102.0, 115.0], [99.0, 104.0], [101.0, 113.0]),
            # 1/8 open=86(>stop 85, 갭 아님)·low=79(장중 stop 터치) →
            # 임계가 85 체결. 본 테스트는 equity curve 순서/누적 검증이지
            # 갭-체결 모델 검증이 아니라 의도적으로 갭 없는 장중 터치 사용
            # (갭-체결은 ADR 0001 2026-05-18, 별도 gap 테스트가 담당).
            _make_ohlcv("B", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                        [100.0, 90.0, 86.0], [101.0, 91.0, 87.0],
                        [99.0, 89.0, 79.0], [90.0, 80.0, 80.0]),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A", "B": "B"})
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A"}, {"ticker": "B"}]}
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 15),
        max_positions=2,
        hold_days=100,  # time exit 멀리 두고 stop/take만 트리거
        stop_loss_pct=0.15,
        take_profit_pct=0.10,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    from swing_trader.nodes.sim_adapter import _compute_realized_curve

    realized = _compute_realized_curve(
        [
            {"exit_date": r["exit_date"], "return_pct": r["return_pct"]}
            for _, r in out.iterrows()
        ],
        2,
    )
    assert len(realized) == 2
    # 청산일 오름차순 (1/7 < 1/8) — A take_profit 먼저, B stop_loss 나중
    assert realized[0]["date"] == "2025-01-07"
    assert realized[1]["date"] == "2025-01-08"
    # net 기준: A=take_profit(100→110), B=stop_loss(100→85), 각 /max_positions(2)
    r_a = _net(100.0, 110.0) / 2
    r_b = _net(100.0, 85.0) / 2
    cum0, cum1 = r_a, r_a + r_b
    assert realized[0]["cumulative_return"] == pytest.approx(cum0)
    assert realized[1]["cumulative_return"] == pytest.approx(cum1)
    peak = cum0  # A가 양수라 1번째가 고점
    expected_dd = (1.0 + cum1 - (1.0 + peak)) / (1.0 + peak)
    assert realized[1]["drawdown"] == pytest.approx(expected_dd)
    assert realized[0]["drawdown"] == pytest.approx(0.0)

    metrics = out.iloc[0]["metrics"]
    assert metrics["win_rate"] == pytest.approx(0.5)
    assert metrics["slot_return_approx"] == pytest.approx(cum1)
    assert metrics["realized_max_drawdown"] == pytest.approx(expected_dd)


def test_equity_curve_has_unique_ascending_dates():
    """곡선은 날짜당 포인트 1개(영업일축).

    같은 date가 중복되면 lightweight-charts(시간 오름차순·유니크 강제)가
    throw → 프론트 전체 백지. 같은 날 2건이 청산돼도 그 날 포인트는 1개다.
    """
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)
    ]
    # A·B 둘 다 1/5 발굴 → 1/6 시가 매수 → hold_days=2 → 1/8 종가 청산 (동일 exit_date)
    ohlcv = pd.concat(
        [
            _make_ohlcv(
                "A", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                [100.0, 102.0, 104.0], [103.0, 105.0, 107.0],
                [99.0, 101.0, 103.0], [101.0, 103.0, 110.0],
            ),
            _make_ohlcv(
                "B", [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                [200.0, 202.0, 204.0], [203.0, 205.0, 207.0],
                [199.0, 201.0, 203.0], [201.0, 203.0, 190.0],
            ),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=business_days, names={"A": "A", "B": "B"}
    )
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A"}, {"ticker": "B"}]}
    )
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=2,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    equity_curve = out.iloc[0]["equity_curve"]
    dates = [p["date"] for p in equity_curve]
    # 영업일마다 1포인트 — 오름차순·유니크
    assert dates == [d.isoformat() for d in business_days]
    assert len(dates) == len(set(dates))  # 유니크
    # 마지막 날 두 건 다 청산 — net 기준 누적: A(100→110), B(200→190), 각 /2
    assert equity_curve[-1]["cumulative_return"] == pytest.approx(
        (_net(100.0, 110.0) + _net(200.0, 190.0)) / 2
    )


def test_empty_trades_does_not_attach_metrics():
    """거래 0건이면 빈 DataFrame 그대로 (기존 작업 단위 3b 호환)."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7)]
    ds = _FakeDataSource(ohlcv=pd.DataFrame(), business_days=business_days)
    sub_runner = _FakeSubRunner({date(2025, 1, 5): []})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 7),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)
    assert len(out) == 0
    # metrics/equity_curve는 빈 결과에 없음 (호환성)
    assert "metrics" not in out.columns or len(out) == 0


def test_no_exit_until_end_keeps_open_position_until_data_end():
    """end_date를 지나서도 청산 조건 안 맞으면 마지막 영업일 종가로 강제 청산."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "A"}]})

    # hold_days=100 — 데이터 범위 밖. 강제 청산되어야 함.
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=100,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    row = out.iloc[0]
    assert row["exit_date"] == date(2025, 1, 8)
    assert row["exit_price"] == 106.0
    assert row["exit_reason"] == "end_of_data"


# ─────────────────────────────────────────────────────────────────────
# Pipeline 통합 — 기존 3a 테스트 유지 + 3b 통합 시나리오
# ─────────────────────────────────────────────────────────────────────


def test_pipeline_runs_trade_meta_node_replaying_sub_pipeline():
    """Source → Trade(mode=백테스트) 그래프 — Pipeline이 메타 노드 만나면 sub_spec 추출 + sub_runner 호출.

    작업 단위 3a 호환 테스트: 백테스트 파라미터 없이도 동작은 못 함. 3b부터는 파라미터 필수.
    여기서는 최소 파라미터 + fake data source로 통합 동작만 확인.
    """
    from swing_trader.nodes import EdgeSpec, NodeSpec, Pipeline, PipelineSpec
    from swing_trader.nodes.registry import clear_registry, register_node
    from tests.nodes._dummies import DummySource

    business_days = [date(2025, 1, 14), date(2025, 1, 15), date(2025, 1, 16)]
    ohlcv = pd.concat(
        [
            _make_ohlcv("005930", [date(2025, 1, 15), date(2025, 1, 16)],
                        [100.0, 105.0], [102.0, 107.0], [99.0, 104.0], [101.0, 106.0]),
            _make_ohlcv("000660", [date(2025, 1, 15), date(2025, 1, 16)],
                        [200.0, 210.0], [205.0, 215.0], [199.0, 209.0], [204.0, 213.0]),
            _make_ohlcv("035420", [date(2025, 1, 15), date(2025, 1, 16)],
                        [150.0, 155.0], [155.0, 160.0], [149.0, 154.0], [154.0, 158.0]),
        ],
        ignore_index=True,
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv,
        business_days=business_days,
        names={"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"},
    )

    clear_registry()
    register_node(DummySource)
    register_node(TradeNode)

    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(
                id="bt",
                type="trade",
                params={
                    "mode": "백테스트",
                    "start_date": "2025-01-14",
                    "end_date": "2025-01-16",
                    "max_positions": 3,
                    "hold_days": 1,
                },
            ),
        ],
        edges=[EdgeSpec(source="src", target="bt")],
        reference_time=date(2025, 1, 14),
    )
    result = Pipeline(spec).run(
        ExecutionContext(data_source=ds, reference_time=date(2025, 1, 14))
    )

    bt_rows = result.node_results["bt"]
    assert {row["ticker"] for row in bt_rows} == {"005930", "000660", "035420"}
    assert result.terminal_node_ids == ["bt"]


# ─────────────────────────────────────────────────────────────────────
# 자본금 레이어 — initial_capital 설정 시만
# ─────────────────────────────────────────────────────────────────────


def test_capital_layer_attaches_won_fields_and_curve():
    """initial_capital 설정 시: 거래행 shares/invested/pnl + ₩ metrics + capital_curve."""
    import math

    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
        initial_capital=1_000_000,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    c, t = 0.00015, 0.0020
    buy_unit = 100.0 * (1 + c)
    shares = math.floor(1_000_000 / buy_unit)  # 보유 0 → equity=cash=initial
    cash_after_buy = 1_000_000 - shares * buy_unit
    proceeds = shares * 106.0 * (1 - c - t)
    expected_final = cash_after_buy + proceeds
    expected_pnl = proceeds - shares * 100.0 * (1 + c)

    row = out.iloc[0]
    assert row["shares"] == shares
    assert row["invested"] == pytest.approx(shares * 100.0)
    assert row["pnl"] == pytest.approx(expected_pnl)

    m = out.iloc[0]["metrics"]
    assert m["initial_capital"] == pytest.approx(1_000_000)
    assert m["final_capital"] == pytest.approx(expected_final)
    assert m["total_pnl"] == pytest.approx(expected_final - 1_000_000)
    assert m["capital_return"] == pytest.approx(expected_final / 1_000_000 - 1)
    assert "capital_max_drawdown" in m

    curve = out.iloc[0]["capital_curve"]
    assert isinstance(curve, list) and len(curve) > 0
    assert curve[-1]["equity"] == pytest.approx(expected_final)
    # cumulative_return은 슬롯 곡선과의 스키마 통일 (지표 정직성 이슈 01 A)
    assert set(curve[0].keys()) == {
        "date", "equity", "cumulative_return", "drawdown"
    }


def _two_trade_setup():
    """A를 1/5 발굴→1/6 진입→1/7 큰 이익 청산, 1/7 재발굴→1/8 진입→1/9 청산."""
    business_days = [date(2025, 1, d) for d in range(5, 11)]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 150.0, 100.0, 100.0],
        highs=[105.0, 205.0, 105.0, 105.0],
        lows=[99.0, 149.0, 99.0, 99.0],
        closes=[110.0, 200.0, 100.0, 100.0],  # 1/7 종가 200 → trade1 큰 이익
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner(
        {date(2025, 1, 5): [{"ticker": "A"}], date(2025, 1, 7): [{"ticker": "A"}]}
    )
    return ds, sub_runner


def test_compounding_true_grows_next_position():
    ds, sub_runner = _two_trade_setup()
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 10),
        max_positions=1,
        hold_days=1,
        initial_capital=1_000_000,
        compounding=True,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx).sort_values("entry_date")

    assert len(out) == 2
    s1, s2 = int(out.iloc[0]["shares"]), int(out.iloc[1]["shares"])
    # trade1 큰 이익 → 현금 증가 → 복리면 trade2가 더 많은 주식
    assert s2 > s1


def test_compounding_false_keeps_fixed_size():
    import math

    ds, sub_runner = _two_trade_setup()
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 10),
        max_positions=1,
        hold_days=1,
        initial_capital=1_000_000,
        compounding=False,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx).sort_values("entry_date")

    assert len(out) == 2
    fixed = math.floor((1_000_000 / 1) / (100.0 * (1 + 0.00015)))
    assert int(out.iloc[0]["shares"]) == fixed
    assert int(out.iloc[1]["shares"]) == fixed  # 고정 — 이익과 무관


def test_skip_entry_when_cannot_afford_one_share():
    """예산이 1주 값에 못 미치면 그 진입은 skip → 거래 0건."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100_000.0, 102_000.0, 104_000.0],
        highs=[103_000.0, 105_000.0, 107_000.0],
        lows=[99_000.0, 101_000.0, 103_000.0],
        closes=[101_000.0, 103_000.0, 106_000.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
        initial_capital=50_000,  # 1주(=10만+) 보다 적음
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert len(out) == 0  # 진입 자체가 skip되어 거래 없음


def test_capital_mdd_reflects_unrealized_holding_loss():
    """보유 중 평가손실이 일별 MTM에 잡혀 capital_max_drawdown<0 (실현은 +)."""
    business_days = [date(2025, 1, d) for d in range(5, 11)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 70.0, 90.0, 115.0],
        highs=[101.0, 72.0, 92.0, 121.0],
        lows=[99.0, 69.0, 89.0, 114.0],
        closes=[100.0, 70.0, 90.0, 120.0],  # 1/7 평가 -30%, 1/9 +20% 청산
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 10),
        max_positions=1,
        hold_days=3,  # 1/6 진입 → 1/9 청산
        initial_capital=1_000_000,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    m = out.iloc[0]["metrics"]
    # 실현은 이익(120 청산)인데 보유 중 1/7 -30% 평가손 → MTM MDD는 크게 음수
    assert m["capital_return"] > 0
    assert m["capital_max_drawdown"] < -0.2
    curve = out.iloc[0]["capital_curve"]
    dips = [p["drawdown"] for p in curve]
    assert min(dips) < -0.2  # 일별 곡선에 평가손실 반영


def test_no_initial_capital_means_zero_capital_fields():
    """initial_capital 미설정이면 자본금 필드 전무 (비파괴 — 오늘과 동일)."""
    business_days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )  # initial_capital 미설정
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert "capital_curve" not in out.columns
    for col in ("shares", "invested", "pnl"):
        assert col not in out.columns
    m = out.iloc[0]["metrics"]
    for k in (
        "initial_capital", "final_capital", "total_pnl",
        "capital_return", "capital_max_drawdown",
    ):
        assert k not in m
    # % metrics는 그대로 — 자본금 키 없이 성과·품질·레거시 키 + 가정 고지 +
    # 곡선 파생 표현만 (metrics v2. assumptions는 성과 숫자가 아니라 그 숫자가
    # 선 가정[이슈 03], monthly_returns·drawdown_events는 같은 곡선을 다르게
    # 자른 표현[이슈 06]이라 자본금 설정과 무관하게 항상 있다)
    assert set(m.keys()) == {
        "total_return", "max_drawdown", "cagr", "sharpe_ratio",
        "sortino_ratio", "calmar_ratio", "win_rate", "trade_count",
        "avg_return", "avg_hold_days", "profit_factor", "exposure",
        "equity_basis", "equity_depleted", "metrics_version",
        "slot_return_approx", "realized_max_drawdown", "trade_edge_ratio",
        "assumptions", "monthly_returns", "drawdown_events",
    }


# ─────────────────────────────────────────────────────────────────────
# 협력적 중단 — 단일 채널(스레드-로컬 sink). context.check_cancelled가
# 아니라 _execute_node가 묶는 sink의 cancel_event로 중단된다.
# ─────────────────────────────────────────────────────────────────────


def test_backtest_cancels_mid_loop_via_unified_sink_channel():
    """시점 순회 루프가 sink의 cancel_event로 중단된다 (context.cancel_event
    미설정 — 새 단일 채널 통일 검증). sub_runner 1회 호출 후 부분 중단."""
    import threading

    from swing_trader.nodes.errors import PipelineCancelledError
    from swing_trader.nodes.progress import restore_sink, set_sink

    cancel = threading.Event()

    class _CancellingSubRunner:
        def __init__(self) -> None:
            self.calls: list[date] = []

        def run_at(self, reference_time):
            from swing_trader.nodes import PipelineResult

            self.calls.append(reference_time)
            cancel.set()  # 첫 발굴 후 중단 신호
            return PipelineResult(node_results={"t": []}, terminal_node_ids=["t"])

        def has_role(self, role):
            return role == "발굴"

        def run_role_at(self, role, reference_time, *, watchlist=None, positions=None):
            return self.run_at(reference_time)

    business_days = [
        date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6),
        date(2025, 1, 7), date(2025, 1, 8),
    ]
    ds = _FakeDataSource(business_days=business_days)
    sub_runner = _CancellingSubRunner()
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 2),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    # context.cancel_event는 일부러 None — 통일된 sink 채널만으로 중단돼야 함
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 2))

    prev = set_sink("bt", lambda e: None, cancel_event=cancel, min_interval=0.0)
    try:
        with pytest.raises(PipelineCancelledError, match="backtest day="):
            TradeNode(params).run_meta(sub_runner, ctx)
    finally:
        restore_sink(prev)

    # 첫 visit day에서 run_at 1회 → 다음 영업일 루프 상단에서 중단 (부분 진행)
    assert len(sub_runner.calls) == 1


# ─────────────────────────────────────────────────────────────────────
# 청산 갭-체결 현실화 (ADR 0001 "추가 — 2026-05-18")
# 임계가를 갭으로 관통하면 그 바의 시가에 체결 — 갭 방향이 선착 결정.
# ─────────────────────────────────────────────────────────────────────


def _bt(ohlcv, **params_kw):
    """진입가 100 고정(1/6 시가) + 1/7 단일 청산 바 시나리오 공통."""
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8),
    ]
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5), end_date=date(2025, 1, 8),
        max_positions=1, hold_days=100, **params_kw,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    return TradeNode(params).run_meta(sub_runner, ctx).iloc[0]


def test_gap_down_through_stop_fills_at_open_not_stop_price():
    # 진입 100, stop=95. 1/7 시가 90이 stop을 갭다운 관통 → 체결 90(시가),
    # 95 아님. 손실이 -stop_loss_pct에 바닥-고정되던 과대 평가 제거.
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 90.0],   # 1/7 갭다운 (open 90 ≤ stop 95)
        highs=[101.0, 92.0],
        lows=[99.0, 88.0],
        closes=[100.0, 89.0],
    )
    row = _bt(ohlcv, stop_loss_pct=0.05)
    assert row["exit_reason"] == "stop_loss"
    assert row["exit_date"] == date(2025, 1, 7)
    assert row["exit_price"] == 90.0                       # 시가 체결(갭)
    assert row["return_pct"] == pytest.approx(_net(100.0, 90.0))


def test_gap_up_through_take_fills_at_open_and_overrides_stop_first():
    # 진입 100, stop=95, take=110. 1/7 시가 112가 take 갭업 관통 →
    # 장 시작에 익절 체결(open 112). 같은 바 low=90이 stop도 터치하지만
    # 갭업이 선착 — 현 stop-우선을 이 경우만 뒤집음(Q1 핵심).
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 112.0],   # 1/7 갭업 (open 112 ≥ take 110)
        highs=[101.0, 113.0],
        lows=[99.0, 90.0],      # 같은 바 stop(95)도 장중 터치
        closes=[100.0, 95.0],
    )
    row = _bt(ohlcv, stop_loss_pct=0.05, take_profit_pct=0.10)
    assert row["exit_reason"] == "take_profit"             # stop 아님
    assert row["exit_price"] == 112.0                      # 시가 체결(갭업)
    assert row["return_pct"] == pytest.approx(_net(100.0, 112.0))


def test_same_bar_intraday_both_touched_no_gap_keeps_stop_first():
    # 진입 100, stop=95, take=110. 1/7 시가 100(갭 아님), 장중 low=94(stop
    # 터치)·high=111(take 터치) 동시 → 장중 경로 불명이라 보수적 stop-우선,
    # 임계가 95 체결 (기존 보수 동작 보존).
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7)],
        opens=[100.0, 100.0],
        highs=[101.0, 111.0],
        lows=[99.0, 94.0],
        closes=[100.0, 105.0],
    )
    row = _bt(ohlcv, stop_loss_pct=0.05, take_profit_pct=0.10)
    assert row["exit_reason"] == "stop_loss"
    assert row["exit_price"] == 95.0                       # 임계가(갭 아님)
    assert row["return_pct"] == pytest.approx(_net(100.0, 95.0))


# ─────────────────────────────────────────────────────────────────────
# 진입일 OHLCV 결손 — 조용한 None 금지, 진단 행 emit
#   (backtest-trade-modal-empty/01: 사용자가 "왜 진입 0인지" 거래 탭에서
#    추적 가능해야 한다는 관측성 요구)
# ─────────────────────────────────────────────────────────────────────


def test_open_position_ohlcv_missing_emits_skip_row_and_no_trade():
    """발굴일(t)에 후보를 찾았으나 진입일(t+1) OHLCV가 결손되면 — 조용한
    None 대신 ``진입_skip(reason="ohlcv_missing")`` 행을 partial_trades sink
    에 emit하고, trades DataFrame은 빈 채로 종료해야 한다.

    환경 측 데이터 결손(과거 미보유·상장 전·거래정지)을 거래 탭에서 즉시
    추적 가능하게 만드는 관측성 요구. 자본부족 skip과 동형 패턴.
    """
    from swing_trader.nodes.progress import restore_sink, set_sink

    business_days = [
        date(2025, 1, 5),  # 발굴일
        date(2025, 1, 6),  # 진입일 — OHLCV 결손
        date(2025, 1, 7),
        date(2025, 1, 8),
    ]
    # 1/6 데이터를 의도적으로 비움 — 1/7·1/8만 채워 ohlcv가 진입일에 결손.
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 7), date(2025, 1, 8)],
        opens=[102.0, 104.0],
        highs=[103.0, 105.0],
        lows=[101.0, 103.0],
        closes=[103.0, 106.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))

    events: list[dict] = []
    prev = set_sink("bt", events.append, min_interval=0.0)
    try:
        result = TradeNode(params).run_meta(sub_runner, ctx)
    finally:
        restore_sink(prev)

    # trades DataFrame은 빈 채로 종료 (진입이 한 번도 성공 안 함)
    assert len(result) == 0, "OHLCV 결손이면 trades 빈 채로 종료해야 함"

    # partial_trades buffer에 진입_skip(ohlcv_missing) 행이 1개 emit돼야 함
    skip_rows = [
        t
        for e in events
        if e.get("type") == "node_progress"
        for t in (e.get("partial_trades") or [])
        if t.get("action") == "진입_skip"
    ]
    assert len(skip_rows) == 1, (
        f"OHLCV 결손 1건 = 진입_skip 1행 emit (실제 {len(skip_rows)})"
    )
    skip = skip_rows[0]
    assert skip["ticker"] == "005930"
    assert skip["name"] == "삼성전자"
    assert skip["date"] == "2025-01-06"   # 결손 영업일(진입일)
    assert skip["reason"] == "ohlcv_missing"
    assert skip["qty"] == 0
    assert skip["price"] == 0.0           # 체결가 산출 전 결손이라 의미값 없음


def test_open_position_ohlcv_present_does_not_emit_skip_row():
    """회귀 가드: 정상 OHLCV 흐름에서는 ohlcv_missing skip 행이 emit되지
    않는다. 진입 행만 partial_trades에 들어와야 한다."""
    from swing_trader.nodes.progress import restore_sink, set_sink

    business_days = [
        date(2025, 1, 5),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    ]
    ohlcv = _make_ohlcv(
        "005930",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
        opens=[100.0, 102.0, 104.0],
        highs=[103.0, 105.0, 107.0],
        lows=[99.0, 101.0, 103.0],
        closes=[101.0, 103.0, 106.0],
    )
    ds = _FakeDataSource(
        ohlcv=ohlcv, business_days=business_days, names={"005930": "삼성전자"}
    )
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "005930"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 8),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))

    events: list[dict] = []
    prev = set_sink("bt", events.append, min_interval=0.0)
    try:
        TradeNode(params).run_meta(sub_runner, ctx)
    finally:
        restore_sink(prev)

    skip_rows = [
        t
        for e in events
        if e.get("type") == "node_progress"
        for t in (e.get("partial_trades") or [])
        if t.get("action") == "진입_skip"
    ]
    assert skip_rows == [], (
        f"정상 OHLCV 흐름에서 ohlcv_missing skip 0건 (실제 {skip_rows})"
    )
    # 진입 행은 1건 (회귀 가드)
    enter_rows = [
        t
        for e in events
        if e.get("type") == "node_progress"
        for t in (e.get("partial_trades") or [])
        if t.get("action") == "진입"
    ]
    assert len(enter_rows) == 1, "정상 흐름에서 진입 1건"


# ─────────────────────────────────────────────────────────────────────
# 라이브 스트리밍 — 진행 중 partial_trades는 끝까지 버퍼링되면 안 된다
# (운영 기본 스로틀 min_interval=0.4 아래서의 회귀 가드)
# ─────────────────────────────────────────────────────────────────────


def test_backtest_streams_partial_trades_under_realistic_throttle():
    """운영 기본 스로틀(min_interval=0.4) 아래서도 거래 행은 백테스트 종료
    전에 점진적으로 송출돼야 한다.

    회귀 가드: tick()의 시간 스로틀은 고빈도 bare progress tick의 폭주만
    억제해야 하며, 버퍼에 실린 domain payload(partial_trades/
    daily_node_counts)는 끝까지 묶어두면 안 된다. 그렇지 않으면 빠른
    백테스트(짧은 기간·캐시 히트)에서 모든 거래 행이 마지막 is_last emit
    하나로 쏟아져 사용자가 진행 상황을 실시간으로 못 본다.

    clock을 0으로 고정 = 영업일 루프가 0.4초보다 빠른 상황 — 기존
    백테스트 테스트는 전부 min_interval=0.0이라 이 경로를 검증 안 했다.
    """
    from swing_trader.nodes.progress import restore_sink, set_sink

    business_days = [
        date(2025, 1, 6),   # 발굴
        date(2025, 1, 7),   # 발굴 + AAA 진입(skip)
        date(2025, 1, 8),   # 발굴 + BBB 진입(skip)
        date(2025, 1, 9),   # 발굴 + CCC 진입(skip)
        date(2025, 1, 10),  # DDD 진입(skip)
        date(2025, 1, 13),
        date(2025, 1, 14),
        date(2025, 1, 15),
    ]
    # 진입 후보 ticker는 ohlcv에 없음 → 매 진입이 ohlcv_missing skip.
    # (빈 DataFrame은 get_ohlcv가 'ticker' 컬럼 접근에서 KeyError → 무관
    #  ticker 1행을 둬 컬럼은 존재하되 후보 매칭은 0건이 되게 한다.)
    ohlcv = _make_ohlcv(
        "999999", [date(2025, 1, 7)], [1.0], [1.0], [1.0], [1.0]
    )
    sub_runner = _FakeSubRunner(
        {
            date(2025, 1, 6): [{"ticker": "AAA"}],
            date(2025, 1, 7): [{"ticker": "BBB"}],
            date(2025, 1, 8): [{"ticker": "CCC"}],
            date(2025, 1, 9): [{"ticker": "DDD"}],
        }
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days)
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 6),
        end_date=date(2025, 1, 15),
        max_positions=1,
        hold_days=2,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 6))

    events: list[dict] = []
    # 운영 기본 스로틀 + 고정 clock — 영업일 루프가 0.4초보다 빠른 회귀.
    prev = set_sink("bt", events.append, min_interval=0.4, clock=lambda: 0.0)
    try:
        TradeNode(params).run_meta(sub_runner, ctx)
    finally:
        restore_sink(prev)

    def skips(evs: list[dict]) -> list[dict]:
        return [
            t
            for e in evs
            if e.get("type") == "node_progress"
            for t in (e.get("partial_trades") or [])
            if t.get("action") == "진입_skip"
        ]

    # 누락 0 — 진입_skip 4건 전부 송출 (수정 전후 공통 불변식).
    assert len(skips(events)) == 4, (
        f"진입_skip 4건 전부 송출돼야 함 (누락 0) — 실제 {len(skips(events))}"
    )
    # 핵심: 마지막 emit '이전'에 진입_skip이 1건 이상 — 점진 스트리밍.
    # 스로틀이 payload를 끝까지 묶으면 전부 is_last emit 1개에만 실려
    # 이 리스트가 비고 "다 끝나야 찍힘" 버그가 재현된다.
    streamed = skips(events[:-1])
    assert streamed, (
        "진입_skip 행이 백테스트 종료(is_last emit) 전에 점진적으로 "
        "송출돼야 함 — 스로틀이 domain payload를 끝까지 버퍼링하면 "
        "사용자가 진행 상황을 실시간으로 못 본다"
    )


def test_daily_node_counts_attached_to_trade_rows():
    """일별 노드 카운트가 이벤트 전용에서 결과 컬럼으로 승격 — 과거 런 재열람용.

    equity_curve와 같은 패턴 (.scratch/history-monitor-merge/issues/01):
    run_history가 이 컬럼을 summary로 lift해 이력 모달 '노드 카운트' 탭이 재열람.
    """
    business_days = [
        date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7),
        date(2025, 1, 8), date(2025, 1, 9),
    ]
    ohlcv = _make_ohlcv(
        "A",
        dates=[date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)],
        opens=[100.0, 100.0, 100.0, 100.0],
        highs=[105.0, 105.0, 105.0, 105.0],
        lows=[99.0, 99.0, 99.0, 99.0],
        closes=[100.0, 110.0, 100.0, 100.0],
    )
    ds = _FakeDataSource(ohlcv=ohlcv, business_days=business_days, names={"A": "A주"})
    sub_runner = _FakeSubRunner({date(2025, 1, 5): [{"ticker": "A"}]})
    params = TradeParams(
        mode="백테스트",
        start_date=date(2025, 1, 5),
        end_date=date(2025, 1, 9),
        max_positions=2,
        hold_days=1,
    )
    ctx = ExecutionContext(data_source=ds, reference_time=date(2025, 1, 5))
    out = TradeNode(params).run_meta(sub_runner, ctx)

    assert "daily_node_counts" in out.columns
    log = out.iloc[0]["daily_node_counts"]
    # 창이 닫힌 뒤로는 발굴이 돌지 않으므로 방문일 = 선언 창의 영업일 수
    assert isinstance(log, list) and len(log) == len(business_days)
    assert [e["date"] for e in log] == [d.isoformat() for d in business_days]
    assert log[0]["date"] == "2025-01-05"
    assert {"node_id": "terminal", "count": 1} in log[0]["items"]
