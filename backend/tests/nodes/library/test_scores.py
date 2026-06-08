"""Score 노드 테스트.

날짜 처리는 ExecutionContext.reference_time을 명시적으로 주입하여 결정성 확보.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.scores import (
    DemandScoreNode,
    MomentumScoreNode,
    RegimeWeightScoreNode,
    RelativeStrengthScoreNode,
    SizeWeightScoreNode,
    VolatilityRatioScoreNode,
    VolatilityScoreNode,
    VolumeScoreNode,
)


class _FakeDataSource(DataSource):
    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        investor: pd.DataFrame | None = None,
        market_cap: pd.DataFrame | None = None,
    ):
        self._ohlcv = ohlcv
        self._investor = investor
        self._market_cap = market_cap

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        if self._ohlcv is None:
            raise NotImplementedError
        return self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        if self._investor is None:
            raise NotImplementedError
        return self._investor[self._investor["ticker"].isin(tickers)].copy()

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        if self._market_cap is None:
            raise NotImplementedError
        return self._market_cap[self._market_cap["ticker"].isin(tickers)].copy()

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError


def _ohlcv_rows(
    ticker: str,
    dates: list[str],
    volumes: list[int],
    closes: list[float] | None = None,
) -> list[dict]:
    """단순화: Score 테스트는 close/high/low가 거의 중요하지 않으므로 기본값 사용."""
    if closes is None:
        closes = [100.0] * len(dates)
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "open": c,
            "high": c,
            "low": c,
            "close": c,
            "volume": v,
        }
        for d, c, v in zip(dates, closes, volumes)
    ]


@pytest.fixture
def reference_time():
    """``ExecutionContext.reference_time``으로 명시할 기준일 (테스트 결정성용)."""
    return date(2026, 5, 14)


def test_volume_score_metadata():
    assert VolumeScoreNode.category == NodeCategory.SCORE
    assert VolumeScoreNode.type_name == "volume_score"


def test_volume_score_assigns_percentile_rank(reference_time):
    # avg_period=2: 직전 2일 평균 거래량 100, 기준일 거래량 ratio: A=3, B=1, C=2
    # → percentile rank * 100: A=100, B≈33.33, C≈66.67
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 300])
        + _ohlcv_rows("B", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 100])
        + _ohlcv_rows("C", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 200])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}])

    node = VolumeScoreNode(VolumeScoreNode.Params(avg_period=2))
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_volume"]))
    assert scores["A"] == pytest.approx(100.0)
    assert scores["B"] == pytest.approx(100 / 3)
    assert scores["C"] == pytest.approx(200 / 3)
    # 행 보존 + 입력 컬럼 유지 검증
    assert len(out) == 3
    assert set(out.columns) == {"ticker", "score_volume"}


def test_volume_score_returns_nan_for_insufficient_data(reference_time):
    # avg_period=3 → 4일 데이터 필요. B는 2일만 줌 → NaN.
    # A는 모집단에서 유일하게 raw 계산 가능 → percentile rank 100.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A",
            ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[100, 100, 100, 300],
        )
        + _ohlcv_rows("B", ["2026-05-13", "2026-05-14"], volumes=[100, 200])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolumeScoreNode(VolumeScoreNode.Params(avg_period=3))
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volume"]))
    assert scores["A"] == pytest.approx(100.0)
    assert pd.isna(scores["B"])


def test_volume_score_returns_nan_when_prior_average_is_zero(reference_time):
    # 거래정지 등으로 직전 N일 거래량이 모두 0이면 ratio가 정의 불가 → NaN
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 300])
        + _ohlcv_rows("B", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[0, 0, 100])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolumeScoreNode(VolumeScoreNode.Params(avg_period=2))
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volume"]))
    assert scores["A"] == pytest.approx(100.0)
    assert pd.isna(scores["B"])


def test_volume_score_preserves_input_columns(reference_time):
    # 입력 컬럼(ticker, name 등)이 출력에도 그대로 — ScoreNode 계약
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 200])
        + _ohlcv_rows("B", ["2026-05-12", "2026-05-13", "2026-05-14"], volumes=[100, 100, 100])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "A", "name": "에이", "marketcap": 1_000_000_000_000},
            {"ticker": "B", "name": "비", "marketcap": 500_000_000_000},
        ]
    )

    node = VolumeScoreNode(VolumeScoreNode.Params(avg_period=2))
    out = node.run([df_in], ctx)
    assert set(out.columns) == {"ticker", "name", "marketcap", "score_volume"}
    assert list(out["name"]) == ["에이", "비"]


def test_volume_score_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = VolumeScoreNode(VolumeScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_volume_score_params_validation():
    with pytest.raises(Exception):
        VolumeScoreNode.Params(avg_period=1)  # avg_period >= 2 필요


# ----------------------------- MomentumScoreNode -----------------------------


def test_momentum_score_metadata():
    assert MomentumScoreNode.category == NodeCategory.SCORE
    assert MomentumScoreNode.type_name == "momentum_score"


def test_momentum_score_assigns_percentile_rank_on_returns(reference_time):
    # period=2: 기준일 close / 2일 전 close - 1 = N일 수익률
    # A: 110/100-1 = 0.10, B: 100/100-1 = 0.00, C: 105/100-1 = 0.05
    # ranking: A=100, C=66.67, B=33.33
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 105, 110],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 100, 100],
        )
        + _ohlcv_rows(
            "C", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 100, 105],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}])

    node = MomentumScoreNode(MomentumScoreNode.Params(period=2))
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_momentum"]))
    assert scores["A"] == pytest.approx(100.0)
    assert scores["B"] == pytest.approx(100 / 3)
    assert scores["C"] == pytest.approx(200 / 3)


def test_momentum_score_returns_nan_for_insufficient_data(reference_time):
    # period=3 → 4일 데이터 필요. B는 2일만 → NaN
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 102, 105, 110],
        )
        + _ohlcv_rows(
            "B", ["2026-05-13", "2026-05-14"], volumes=[0, 0], closes=[100, 110],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = MomentumScoreNode(MomentumScoreNode.Params(period=3))
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_momentum"]))
    assert scores["A"] == pytest.approx(100.0)
    assert pd.isna(scores["B"])


def test_momentum_score_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = MomentumScoreNode(MomentumScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_momentum_score_params_validation():
    with pytest.raises(Exception):
        MomentumScoreNode.Params(period=0)  # period >= 1 필요


# ----------------------------- DemandScoreNode -----------------------------


def _investor_rows(
    ticker: str, dates: list[str], foreign: list[int], institution: list[int]
) -> list[dict]:
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "foreign_net_buy": f,
            "institution_net_buy": i,
        }
        for d, f, i in zip(dates, foreign, institution)
    ]


def test_demand_score_metadata():
    assert DemandScoreNode.category == NodeCategory.SCORE
    assert DemandScoreNode.type_name == "demand_score"


def test_demand_score_assigns_percentile_rank_on_weighted_sum(reference_time):
    # period=2 (기준일 포함 직전 2일): weight_foreign=1, weight_institution=1
    # A: 1*(100+200) + 1*(50+50) = 400
    # B: 1*(-100-100) + 1*(50+50) = -100
    # C: 1*(50+50) + 1*(100+100) = 300
    # ranking: A=100, C=66.67, B=33.33
    investor = pd.DataFrame(
        _investor_rows("A", ["2026-05-13", "2026-05-14"], foreign=[100, 200], institution=[50, 50])
        + _investor_rows(
            "B", ["2026-05-13", "2026-05-14"], foreign=[-100, -100], institution=[50, 50]
        )
        + _investor_rows(
            "C", ["2026-05-13", "2026-05-14"], foreign=[50, 50], institution=[100, 100]
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}, {"ticker": "C"}])

    node = DemandScoreNode(
        DemandScoreNode.Params(period=2, weight_foreign=1.0, weight_institution=1.0)
    )
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_demand"]))
    assert scores["A"] == pytest.approx(100.0)
    assert scores["C"] == pytest.approx(200 / 3)
    assert scores["B"] == pytest.approx(100 / 3)


def test_demand_score_respects_weights(reference_time):
    # weight_foreign=2, weight_institution=0.5
    # A: 2*(100+200) + 0.5*(50+50) = 600 + 50 = 650
    # B: 2*(-100-100) + 0.5*(50+50) = -400 + 50 = -350
    # ranking: A > B → A=100, B=50
    investor = pd.DataFrame(
        _investor_rows("A", ["2026-05-13", "2026-05-14"], foreign=[100, 200], institution=[50, 50])
        + _investor_rows(
            "B", ["2026-05-13", "2026-05-14"], foreign=[-100, -100], institution=[50, 50]
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = DemandScoreNode(
        DemandScoreNode.Params(period=2, weight_foreign=2.0, weight_institution=0.5)
    )
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_demand"]))
    assert scores["A"] == pytest.approx(100.0)
    assert scores["B"] == pytest.approx(50.0)


def test_demand_score_with_zero_weight_ignores_that_side(reference_time):
    # weight_foreign=0 → 기관만 본다. 기관: A=200, B=100. ranking: A=100, B=50.
    # 외국인은 A가 음수지만 무시되므로 A가 1등.
    investor = pd.DataFrame(
        _investor_rows("A", ["2026-05-13", "2026-05-14"], foreign=[-1000, -1000], institution=[100, 100])
        + _investor_rows("B", ["2026-05-13", "2026-05-14"], foreign=[100, 100], institution=[50, 50])
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = DemandScoreNode(
        DemandScoreNode.Params(period=2, weight_foreign=0.0, weight_institution=1.0)
    )
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_demand"]))
    assert scores["A"] == pytest.approx(100.0)
    assert scores["B"] == pytest.approx(50.0)


def test_demand_score_returns_nan_for_insufficient_data(reference_time):
    # period=3 → 3일 데이터 필요. B는 1일만 → NaN
    investor = pd.DataFrame(
        _investor_rows(
            "A",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[100, 100, 100],
            institution=[50, 50, 50],
        )
        + _investor_rows("B", ["2026-05-14"], foreign=[100], institution=[50])
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = DemandScoreNode(
        DemandScoreNode.Params(period=3, weight_foreign=1.0, weight_institution=1.0)
    )
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_demand"]))
    assert scores["A"] == pytest.approx(100.0)
    assert pd.isna(scores["B"])


def test_demand_score_fail_fast_when_kis_returns_empty(reference_time):
    # KIS inquire-investor가 빈 응답(reference_time이 API 응답 범위 밖) →
    # 조용한 NaN 전파 대신 명확한 NodeContractError + 안내 메시지.
    from swing_trader.nodes.errors import NodeContractError

    investor = pd.DataFrame(
        columns=["ticker", "date", "foreign_net_buy", "institution_net_buy"]
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = DemandScoreNode(DemandScoreNode.Params())
    with pytest.raises(NodeContractError) as exc_info:
        node.run([df_in], ctx)
    msg = str(exc_info.value)
    # 사용자 액션 안내가 메시지에 포함돼 즉시 진단 가능
    assert "외국인/기관" in msg or "수급" in msg
    assert "score_demand" in msg or "기준일" in msg


def test_demand_score_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = DemandScoreNode(DemandScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_demand_score_params_validation():
    with pytest.raises(Exception):
        DemandScoreNode.Params(period=0)  # period >= 1
    with pytest.raises(Exception):
        DemandScoreNode.Params(weight_foreign=-1.0)  # 가중치 음수 금지


# ----------------------------- RelativeStrengthScoreNode -----------------------------


class _IndexFakeDataSource(_FakeDataSource):
    """``_FakeDataSource`` + ``get_index_ohlcv`` (index_code → DataFrame dict)."""

    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        index_ohlcv: dict[str, pd.DataFrame] | None = None,
    ):
        super().__init__(ohlcv=ohlcv)
        self._index_ohlcv = index_ohlcv or {}
        self.index_calls: list[tuple] = []

    def get_index_ohlcv(self, index_code: str, start: date, end: date) -> pd.DataFrame:
        self.index_calls.append((index_code, start, end))
        if index_code not in self._index_ohlcv:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        df = self._index_ohlcv[index_code].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)


def _index_rows(dates: list[str], closes: list[float]) -> list[dict]:
    return [
        {"date": pd.Timestamp(d), "open": c, "high": c, "low": c, "close": c, "volume": 0}
        for d, c in zip(dates, closes)
    ]


def test_relative_strength_is_stock_return_minus_index_return(reference_time):
    # period=2: 종목 A +10% (100→110), 지수 KOSPI +4% (100→104)
    # → score_rel_strength = 0.10 - 0.04 = 0.06 (raw 스프레드, 백분위 아님)
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 105, 110],
        )
    )
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(["2026-05-12", "2026-05-13", "2026-05-14"], [100, 102, 104])
        )
    }
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RelativeStrengthScoreNode(
        RelativeStrengthScoreNode.Params(index="KOSPI", period=2)
    )
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_rel_strength"]))
    assert scores["A"] == pytest.approx(0.06)


def test_relative_strength_metadata():
    assert RelativeStrengthScoreNode.category == NodeCategory.SCORE
    assert RelativeStrengthScoreNode.type_name == "relative_strength_score"


def test_relative_strength_negative_when_stock_underperforms_market(reference_time):
    # ★ 모멘텀과 갈리는 핵심: A는 +2%(올랐지만) 시장은 +10% → 상대강도 음수(시장에 짐)
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 101, 102],
        )
    )
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(["2026-05-12", "2026-05-13", "2026-05-14"], [100, 105, 110])
        )
    }
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RelativeStrengthScoreNode(
        RelativeStrengthScoreNode.Params(index="KOSPI", period=2)
    )
    out = node.run([df_in], ctx)
    # 0.02 - 0.10 = -0.08 → 올랐어도 시장보다 약함
    assert out["score_rel_strength"].iloc[0] == pytest.approx(-0.08)


def test_relative_strength_maps_index_label_to_kis_code(reference_time):
    # KOSDAQ 라벨 → KIS 지수 코드 "1001"로 조회
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 105, 110],
        )
    )
    index_ohlcv = {
        "1001": pd.DataFrame(
            _index_rows(["2026-05-12", "2026-05-13", "2026-05-14"], [100, 102, 104])
        )
    }
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RelativeStrengthScoreNode(
        RelativeStrengthScoreNode.Params(index="KOSDAQ", period=2)
    )
    out = node.run([df_in], ctx)
    assert any(call[0] == "1001" for call in fake.index_calls)
    assert out["score_rel_strength"].iloc[0] == pytest.approx(0.06)


def test_relative_strength_nan_for_insufficient_stock_data(reference_time):
    # period=3 → 종목 4행 필요. B는 2행만 → NaN. A는 충분.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 102, 105, 110],
        )
        + _ohlcv_rows(
            "B", ["2026-05-13", "2026-05-14"], volumes=[0, 0], closes=[100, 110]
        )
    )
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(
                ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
                [100, 101, 102, 103],
            )
        )
    }
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = RelativeStrengthScoreNode(
        RelativeStrengthScoreNode.Params(index="KOSPI", period=3)
    )
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_rel_strength"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_relative_strength_all_nan_when_index_data_insufficient(reference_time):
    # 지수 데이터가 period+1 미만 → 기준 자체가 없어 전부 NaN
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 105, 110],
        )
    )
    index_ohlcv = {"0001": pd.DataFrame(_index_rows(["2026-05-14"], [104]))}
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RelativeStrengthScoreNode(
        RelativeStrengthScoreNode.Params(index="KOSPI", period=2)
    )
    out = node.run([df_in], ctx)
    assert pd.isna(out["score_rel_strength"].iloc[0])


def test_relative_strength_preserves_input_columns(reference_time):
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 105, 110],
        )
    )
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(["2026-05-12", "2026-05-13", "2026-05-14"], [100, 102, 104])
        )
    }
    fake = _IndexFakeDataSource(ohlcv=ohlcv, index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A", "name": "에이", "marketcap": 1_000_000_000_000}])

    node = RelativeStrengthScoreNode(RelativeStrengthScoreNode.Params(period=2))
    out = node.run([df_in], ctx)
    assert set(out.columns) == {"ticker", "name", "marketcap", "score_rel_strength"}


def test_relative_strength_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = RelativeStrengthScoreNode(RelativeStrengthScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_relative_strength_params_validation():
    with pytest.raises(Exception):
        RelativeStrengthScoreNode.Params(period=0)  # period >= 1
    with pytest.raises(Exception):
        RelativeStrengthScoreNode.Params(index="NASDAQ")  # Literal["KOSPI","KOSDAQ"] 위반


# ----------------------------- VolatilityScoreNode -----------------------------


def test_volatility_score_metadata():
    assert VolatilityScoreNode.category == NodeCategory.SCORE
    assert VolatilityScoreNode.type_name == "volatility_score"


def test_volatility_score_is_negative_stddev_of_daily_returns(reference_time):
    # period=2: 종가 [100, 110, 99] → 일간수익률 [+0.10, -0.10]
    # 표본표준편차(ddof=1) = sqrt(((0.1)^2 + (-0.1)^2) / 1) = sqrt(0.02) ≈ 0.141421
    # score_volatility = -0.141421 (부호 반전 — 저변동성일수록 0에 가까운 높은 점수)
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 110, 99],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = VolatilityScoreNode(VolatilityScoreNode.Params(period=2))
    out = node.run([df_in], ctx)

    expected = -float(pd.Series([0.10, -0.10]).std(ddof=1))
    assert out["score_volatility"].iloc[0] == pytest.approx(expected)


def test_volatility_score_lower_volatility_gets_higher_score(reference_time):
    # ★ 핵심 수용기준: 변동성이 낮을수록 높은 점수 (방향 반전)
    # A: 매일 +10% 일정 상승 [100,110,121] → 수익률 [0.1, 0.1] → std=0 → score=0
    # B: 출렁임 [100,110,99]            → 수익률 [0.1,-0.1] → std>0 → score<0
    # 모멘텀은 A가 높지만 변동성 점수는 '흔들림'만 본다 → A(저변동성)가 더 높은 점수.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 110, 121],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 110, 99],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityScoreNode(VolatilityScoreNode.Params(period=2))
    out = node.run([df_in], ctx)

    scores = dict(zip(out["ticker"], out["score_volatility"]))
    assert scores["A"] == pytest.approx(0.0)
    assert scores["B"] < scores["A"]


def test_volatility_score_returns_nan_for_insufficient_data(reference_time):
    # period=3 → 일간수익률 3개 → 종가 4개 필요. B는 3개만 → NaN. A는 충분.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 102, 101, 103],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 102, 101],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityScoreNode(VolatilityScoreNode.Params(period=3))
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volatility"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_volatility_score_returns_nan_when_close_non_positive(reference_time):
    # 거래정지/이상치로 종가에 0 이하가 섞이면 수익률(나눗셈)이 깨짐 → NaN으로 방어.
    # period=3 → 종가 4개. B는 4개지만 0 포함 → NaN. A는 정상.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 102, 101, 103],
        )
        + _ohlcv_rows(
            "B", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 0, 101, 103],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityScoreNode(VolatilityScoreNode.Params(period=3))
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volatility"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_volatility_score_preserves_input_columns(reference_time):
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 102, 101],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [{"ticker": "A", "name": "에이", "marketcap": 1_000_000_000_000}]
    )

    node = VolatilityScoreNode(VolatilityScoreNode.Params(period=2))
    out = node.run([df_in], ctx)
    assert set(out.columns) == {"ticker", "name", "marketcap", "score_volatility"}


def test_volatility_score_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = VolatilityScoreNode(VolatilityScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_volatility_score_params_validation():
    with pytest.raises(Exception):
        VolatilityScoreNode.Params(period=1)  # period >= 2 (표준편차는 최소 2개 수익률)


# ----------------------------- VolatilityRatioScoreNode -----------------------------


def test_volatility_ratio_is_current_over_baseline_volatility(reference_time):
    # short=2, long=4: 종가 5개 → 일간수익률 4개.
    # current = 최근 2개 수익률 표준편차, baseline = 최근 4개 표준편차, ratio = current/baseline.
    closes = [100.0, 110.0, 99.0, 108.0, 97.0]
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A",
            ["2026-05-08", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0, 0],
            closes=closes,
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)

    all_returns = pd.Series(closes).pct_change().dropna()
    current = all_returns.iloc[-2:].std(ddof=1)
    baseline = all_returns.iloc[-4:].std(ddof=1)
    expected = current / baseline
    assert out["score_volatility_ratio"].iloc[0] == pytest.approx(expected)


def test_volatility_ratio_returns_nan_for_insufficient_data(reference_time):
    # long_period=4 → 평소 변동성에 종가 5개 필요. B는 3개만 → NaN. A는 충분.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-08", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0, 0], closes=[100, 102, 101, 103, 102],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 102, 101],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volatility_ratio"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_volatility_ratio_params_validation():
    with pytest.raises(Exception):
        VolatilityRatioScoreNode.Params(short_period=1)  # short_period >= 2 필요
    with pytest.raises(Exception):
        # 평소(long)는 현재(short)보다 길어야 의미가 있다
        VolatilityRatioScoreNode.Params(short_period=20, long_period=10)


_RATIO_DATES = ["2026-05-08", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]


def test_volatility_ratio_below_one_when_recent_is_calmer(reference_time):
    # 과거엔 크게 출렁(140), 최근 3일은 잔잔 → current < baseline → 비율 < 1 (수축, 진입 신호)
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _RATIO_DATES, volumes=[0] * 5, closes=[100, 140, 100, 100.2, 100.1])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    assert out["score_volatility_ratio"].iloc[0] < 1.0


def test_volatility_ratio_above_one_when_recent_is_wilder(reference_time):
    # 과거엔 잔잔, 최근에 급변(70) → current > baseline → 비율 > 1 (이탈, 청산/퇴출 신호)
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _RATIO_DATES, volumes=[0] * 5, closes=[100, 100.1, 100.05, 100.15, 70])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    assert out["score_volatility_ratio"].iloc[0] > 1.0


def test_volatility_ratio_returns_nan_when_baseline_volatility_is_zero(reference_time):
    # 평소 구간 종가가 전부 동일 → 평소 변동성 0 → 비율 정의 불가 → NaN
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _RATIO_DATES, volumes=[0] * 5, closes=[100, 102, 101, 103, 102])
        + _ohlcv_rows("B", _RATIO_DATES, volumes=[0] * 5, closes=[100, 100, 100, 100, 100])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volatility_ratio"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_volatility_ratio_returns_nan_when_close_non_positive(reference_time):
    # 거래정지/이상치로 종가에 0 이하가 섞이면 수익률이 깨짐 → NaN으로 방어
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _RATIO_DATES, volumes=[0] * 5, closes=[100, 102, 101, 103, 102])
        + _ohlcv_rows("B", _RATIO_DATES, volumes=[0] * 5, closes=[100, 0, 101, 103, 102])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    scores = dict(zip(out["ticker"], out["score_volatility_ratio"]))
    assert not pd.isna(scores["A"])
    assert pd.isna(scores["B"])


def test_volatility_ratio_preserves_input_columns(reference_time):
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _RATIO_DATES, volumes=[0] * 5, closes=[100, 102, 101, 103, 102])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A", "name": "에이", "marketcap": 1_000_000_000_000}])

    node = VolatilityRatioScoreNode(
        VolatilityRatioScoreNode.Params(short_period=2, long_period=4)
    )
    out = node.run([df_in], ctx)
    assert set(out.columns) == {"ticker", "name", "marketcap", "score_volatility_ratio"}


def test_volatility_ratio_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = VolatilityRatioScoreNode(VolatilityRatioScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_volatility_ratio_metadata():
    assert VolatilityRatioScoreNode.category == NodeCategory.SCORE
    assert VolatilityRatioScoreNode.type_name == "volatility_ratio_score"


# ----------------------------- SizeWeightScoreNode -----------------------------


def test_size_weight_metadata():
    assert SizeWeightScoreNode.category == NodeCategory.SCORE
    assert SizeWeightScoreNode.type_name == "size_weight_score"


def test_size_weight_is_target_over_volatility(reference_time):
    # period=2: 종가 [100, 110, 99] → 일간수익률 [+0.10, -0.10]
    # 표본표준편차(ddof=1) = sqrt(0.02) ≈ 0.141421
    # weight = clamp(target ÷ vol, [floor, cap]) = 0.1 / 0.141421 ≈ 0.7071 (clamp 안)
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 110, 99],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(
            target_volatility=0.1, floor=0.5, cap=2.0, period=2
        )
    )
    out = node.run([df_in], ctx)

    vol = float(pd.Series([0.10, -0.10]).std(ddof=1))
    assert out["weight_size"].iloc[0] == pytest.approx(0.1 / vol)


def test_size_weight_lower_volatility_gets_larger_weight(reference_time):
    # ★ 핵심 수용기준: 저변동성일수록 큰 비중 배율 (변동성 반비례)
    # A: 작은 출렁임 [100, 101, 100] → 낮은 vol → 큰 배율
    # B: 큰 출렁임 [100, 110, 99]    → 높은 vol → 작은 배율
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 101, 100],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 110, 99],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(
            target_volatility=0.05, floor=0.1, cap=10.0, period=2
        )
    )
    out = node.run([df_in], ctx)
    weights = dict(zip(out["ticker"], out["weight_size"]))
    assert weights["A"] > weights["B"]


def test_size_weight_clamps_to_cap_when_volatility_tiny(reference_time):
    # 변동성이 target보다 훨씬 작으면 target/vol이 cap을 초과 → cap으로 잘림
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 100.1, 100],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(
            target_volatility=0.5, floor=0.5, cap=2.0, period=2
        )
    )
    out = node.run([df_in], ctx)
    assert out["weight_size"].iloc[0] == pytest.approx(2.0)


def test_size_weight_clamps_to_floor_when_volatility_huge(reference_time):
    # 변동성이 target보다 훨씬 크면 target/vol이 floor 미만 → floor로 잘림
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 200, 100],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(
            target_volatility=0.01, floor=0.5, cap=2.0, period=2
        )
    )
    out = node.run([df_in], ctx)
    assert out["weight_size"].iloc[0] == pytest.approx(0.5)


def test_size_weight_returns_nan_for_insufficient_data(reference_time):
    # period=3 → 일간수익률 3개 → 종가 4개 필요. B는 3개만 → NaN.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 102, 101, 103],
        )
        + _ohlcv_rows(
            "B", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 102, 101],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(target_volatility=0.02, period=3)
    )
    out = node.run([df_in], ctx)
    weights = dict(zip(out["ticker"], out["weight_size"]))
    assert not pd.isna(weights["A"])
    assert pd.isna(weights["B"])


def test_size_weight_returns_nan_when_close_non_positive(reference_time):
    # 종가에 0 이하가 섞이면 수익률이 깨짐 → NaN 방어 (다른 변동성 노드 일관)
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0, 0], closes=[100, 0, 101, 103],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(target_volatility=0.02, period=3)
    )
    out = node.run([df_in], ctx)
    assert pd.isna(out["weight_size"].iloc[0])


def test_size_weight_preserves_input_columns(reference_time):
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-12", "2026-05-13", "2026-05-14"],
            volumes=[0, 0, 0], closes=[100, 102, 101],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A", "name": "에이", "score_rel_strength": 0.3}])

    node = SizeWeightScoreNode(
        SizeWeightScoreNode.Params(target_volatility=0.02, period=2)
    )
    out = node.run([df_in], ctx)
    assert set(out.columns) == {
        "ticker", "name", "score_rel_strength", "weight_size"
    }


def test_size_weight_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = SizeWeightScoreNode(SizeWeightScoreNode.Params(target_volatility=0.02))
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_size_weight_params_validation():
    with pytest.raises(Exception):
        SizeWeightScoreNode.Params(target_volatility=0)  # > 0
    with pytest.raises(Exception):
        SizeWeightScoreNode.Params(target_volatility=0.02, floor=0)  # floor > 0
    with pytest.raises(Exception):
        # floor must be <= cap
        SizeWeightScoreNode.Params(target_volatility=0.02, floor=3.0, cap=2.0)
    with pytest.raises(Exception):
        SizeWeightScoreNode.Params(target_volatility=0.02, period=1)  # period >= 2


# ----------------------------- RegimeWeightScoreNode -----------------------------


def test_regime_weight_full_in_index_uptrend(reference_time):
    # 지수 MA 정배열(short>mid>long) + 종가>short MA → 1번 구간 = regime1_weight
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(
                ["2026-05-09", "2026-05-10", "2026-05-11",
                 "2026-05-12", "2026-05-13", "2026-05-14"],
                [100, 101, 102, 103, 104, 105],
            )
        )
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(
            index="KOSPI", short=2, mid=3, long=4,
            regime1_weight=1.0, regime2_weight=0.8, regime3_weight=0.0,
        )
    )
    out = node.run([df_in], ctx)

    assert out["weight_regime"].iloc[0] == pytest.approx(1.0)
    assert out["weight_regime"].iloc[1] == pytest.approx(1.0)  # 전 종목 동일


def test_regime_weight_reduced_above_ma_not_aligned(reference_time):
    # 종가 > 20MA(short) 이지만 정배열 아님(short<mid<long 역배열) → 2번 = regime2_weight
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(
                ["2026-05-09", "2026-05-10", "2026-05-11",
                 "2026-05-12", "2026-05-13", "2026-05-14"],
                [110, 108, 106, 104, 102, 103],
            )
        )
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(
            index="KOSPI", short=2, mid=3, long=4,
            regime1_weight=1.0, regime2_weight=0.8, regime3_weight=0.0,
        )
    )
    out = node.run([df_in], ctx)
    assert out["weight_regime"].iloc[0] == pytest.approx(0.8)


def test_regime_weight_zero_below_ma20(reference_time):
    # 종가 < 20MA(short) → 3번 = regime3_weight (게이트 중복 안전망)
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(
                ["2026-05-09", "2026-05-10", "2026-05-11",
                 "2026-05-12", "2026-05-13", "2026-05-14"],
                [105, 104, 103, 102, 101, 100],
            )
        )
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(
            index="KOSPI", short=2, mid=3, long=4,
            regime1_weight=1.0, regime2_weight=0.8, regime3_weight=0.0,
        )
    )
    out = node.run([df_in], ctx)
    assert out["weight_regime"].iloc[0] == pytest.approx(0.0)


def test_regime_weight_nan_for_insufficient_index_data(reference_time):
    # 지수 데이터가 long 미만 → NaN → 엔진 폴백 1.0(균등)
    index_ohlcv = {
        "0001": pd.DataFrame(_index_rows(["2026-05-13", "2026-05-14"], [100, 101]))
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(index="KOSPI", short=2, mid=3, long=4)
    )
    out = node.run([df_in], ctx)
    assert pd.isna(out["weight_regime"].iloc[0])


def test_regime_weight_empty_input_yields_empty_column(reference_time):
    fake = _IndexFakeDataSource(index_ohlcv={})
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    out = RegimeWeightScoreNode(RegimeWeightScoreNode.Params()).run(
        [pd.DataFrame(columns=["ticker"])], ctx
    )
    assert "weight_regime" in out.columns
    assert len(out) == 0


def test_regime_weight_preserves_input_columns(reference_time):
    # weight_size(발굴 운반)와 공존 — 둘 다 진입까지 운반되어 엔진이 곱한다
    index_ohlcv = {
        "0001": pd.DataFrame(
            _index_rows(
                ["2026-05-09", "2026-05-10", "2026-05-11",
                 "2026-05-12", "2026-05-13", "2026-05-14"],
                [100, 101, 102, 103, 104, 105],
            )
        )
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [{"ticker": "A", "name": "에이", "score_rel_strength": 0.3, "weight_size": 1.5}]
    )

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(index="KOSPI", short=2, mid=3, long=4)
    )
    out = node.run([df_in], ctx)
    assert set(out.columns) == {
        "ticker", "name", "score_rel_strength", "weight_size", "weight_regime"
    }


def test_regime_weight_maps_index_label_to_kis_code(reference_time):
    index_ohlcv = {
        "1001": pd.DataFrame(
            _index_rows(
                ["2026-05-09", "2026-05-10", "2026-05-11",
                 "2026-05-12", "2026-05-13", "2026-05-14"],
                [100, 101, 102, 103, 104, 105],
            )
        )
    }
    fake = _IndexFakeDataSource(index_ohlcv=index_ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = RegimeWeightScoreNode(
        RegimeWeightScoreNode.Params(index="KOSDAQ", short=2, mid=3, long=4)
    )
    node.run([df_in], ctx)
    assert any(call[0] == "1001" for call in fake.index_calls)


def test_regime_weight_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = RegimeWeightScoreNode(RegimeWeightScoreNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_regime_weight_metadata():
    assert RegimeWeightScoreNode.category == NodeCategory.SCORE
    assert RegimeWeightScoreNode.type_name == "regime_weight_score"


def test_regime_weight_params_validation():
    with pytest.raises(Exception):
        RegimeWeightScoreNode.Params(short=60, mid=20, long=120)  # short<mid<long 위반
    with pytest.raises(Exception):
        RegimeWeightScoreNode.Params(regime1_weight=-0.1)  # ge=0.0
