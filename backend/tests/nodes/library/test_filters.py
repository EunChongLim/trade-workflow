"""BoxBreakoutFilterNode 테스트.

날짜 처리는 ExecutionContext.reference_time을 명시적으로 주입하여 결정성 확보.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import (
    BoxBreakoutFilterNode,
    ForeignNetBuyFilterNode,
    InstitutionNetBuyFilterNode,
    MarketCapRangeFilterNode,
    MovingAverageAlignedFilterNode,
    MovingAverageSlopeFilterNode,
    NDayHighFilterNode,
    OverheatFilterNode,
    PriceVsMovingAverageFilterNode,
    VolumeSurgeFilterNode,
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
        self.calls: list[tuple[list[str], date, date]] = []

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        if self._ohlcv is None:
            raise NotImplementedError
        self.calls.append((list(tickers), start, end))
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
    closes: list[float],
    highs: list[float],
    lows: list[float],
    volumes: list[int] | None = None,
) -> list[dict]:
    if volumes is None:
        volumes = [0] * len(dates)
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "open": c,
            "high": h,
            "low": low,
            "close": c,
            "volume": v,
        }
        for d, c, h, low, v in zip(dates, closes, highs, lows, volumes)
    ]


@pytest.fixture
def reference_time():
    """``ExecutionContext.reference_time``으로 명시할 기준일 (테스트 결정성용)."""
    return date(2026, 5, 14)


# ----------------------------- OverheatFilterNode -----------------------------


def test_overheat_metadata():
    assert OverheatFilterNode.category == NodeCategory.FILTER
    assert OverheatFilterNode.type_name == "overheat_filter"


def test_overheat_all_off_is_passthrough(reference_time):
    # 모든 가설 None(기본) → 전부 통과 (no-op, 후방호환)
    dates = ["2026-05-12", "2026-05-13", "2026-05-14"]
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", dates, [100, 150, 200], [100, 150, 200], [100, 150, 200])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    out = OverheatFilterNode(OverheatFilterNode.Params()).run(
        [pd.DataFrame([{"ticker": "A"}])], ctx
    )
    assert set(out["ticker"]) == {"A"}


def test_overheat_excludes_far_above_mid_ma(reference_time):
    # 가설 B: 종가가 중기선(mid_period) 대비 max_dev_mid_pct 이상 위 = 과열 → 제외
    dates = ["2026-05-09", "2026-05-12", "2026-05-13", "2026-05-14"]
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", dates, [100, 100, 100, 150], [100, 100, 100, 150], [100, 100, 100, 150])
        + _ohlcv_rows("B", dates, [100, 101, 102, 103], [100, 101, 102, 103], [100, 101, 102, 103])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    node = OverheatFilterNode(
        OverheatFilterNode.Params(mid_period=3, max_dev_mid_pct=0.2)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"B"}  # A(이격 28.6%)는 과열 제외


def test_overheat_excludes_high_gain(reference_time):
    # 가설 A: 최근 gain_lookback일 상승률 ≥ max_gain_pct → 제외
    dates = ["2026-05-08", "2026-05-09", "2026-05-12", "2026-05-13", "2026-05-14"]
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", dates, [90, 100, 100, 100, 140], [90, 100, 100, 100, 140], [90, 100, 100, 100, 140])
        + _ohlcv_rows("B", dates, [100, 101, 102, 103, 104], [100, 101, 102, 103, 104], [100, 101, 102, 103, 104])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    node = OverheatFilterNode(
        OverheatFilterNode.Params(gain_lookback=3, max_gain_pct=0.3)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"B"}  # A(+40%)는 과열 제외


def test_overheat_excludes_far_above_long_ma(reference_time):
    # 가설 C: 종가가 장기선(long_period) 대비 max_dev_long_pct 이상 위 → 제외
    dates = ["2026-05-09", "2026-05-12", "2026-05-13", "2026-05-14"]
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", dates, [100, 100, 100, 150], [100, 100, 100, 150], [100, 100, 100, 150])
        + _ohlcv_rows("B", dates, [100, 101, 102, 103], [100, 101, 102, 103], [100, 101, 102, 103])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    node = OverheatFilterNode(
        OverheatFilterNode.Params(long_period=3, max_dev_long_pct=0.2)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"B"}


def test_overheat_excludes_falling_knife(reference_time):
    # 가설 E: 최근 high_lookback일 고점 대비 (고점−종가)/고점 ≥ max_drop_pct → 제외
    dates = ["2026-05-09", "2026-05-12", "2026-05-13", "2026-05-14"]
    ohlcv = pd.DataFrame(
        # A: 고점 125 후 종가 90으로 급락 (-28%) → 떨어지는 칼날
        _ohlcv_rows("A", dates, [100, 120, 110, 90], [100, 125, 115, 95], [98, 118, 108, 88])
        # B: 완만 상승, 고점 대비 거의 안 빠짐
        + _ohlcv_rows("B", dates, [100, 101, 102, 103], [101, 102, 103, 104], [99, 100, 101, 102])
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])
    node = OverheatFilterNode(
        OverheatFilterNode.Params(high_lookback=4, max_drop_pct=0.2)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"B"}  # A(고점대비 -28%)는 떨어지는 칼날 제외


def test_overheat_raises_when_no_data_source():
    node = OverheatFilterNode(OverheatFilterNode.Params(max_gain_pct=0.3))
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([pd.DataFrame([{"ticker": "A"}])], ExecutionContext())


def test_box_breakout_metadata():
    assert BoxBreakoutFilterNode.category == NodeCategory.FILTER
    assert BoxBreakoutFilterNode.type_name == "box_breakout_filter"


def test_box_breakout_passes_ticker_that_broke_out(reference_time):
    # box_period=3, breakout_pct=5
    # 직전 3일 high.max() = 100, 기준일 close = 110 → 110 > 100*1.05=105 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 110],
            highs=[92, 97, 100, 99, 112],
            lows=[88, 93, 95, 96, 105],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_box_breakout_filters_out_non_breakout(reference_time):
    # 기준일 close=104 → 100*1.05=105 미만 → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 104],
            highs=[92, 97, 100, 99, 105],
            lows=[88, 93, 95, 96, 102],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]  # 컬럼 보존


def test_box_breakout_mixed_tickers(reference_time):
    # 두 종목: 005930은 돌파, 000660은 미돌파
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 100, 98, 110],
            highs=[92, 97, 100, 99, 112],
            lows=[88, 93, 95, 96, 105],
        )
        + _ohlcv_rows(
            "000660",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[200, 210, 215, 208, 220],
            highs=[205, 212, 220, 210, 222],  # 직전 박스 high.max=220
            lows=[195, 205, 210, 205, 215],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )

    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_box_breakout_skips_tickers_with_insufficient_data(reference_time):
    # box_period=3 필요 + 기준일 1일 = 4일 데이터 필요. 3일만 줌 → 자동 skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 100, 200],
            highs=[100, 100, 200],
            lows=[100, 100, 100],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params(box_period=3, breakout_pct=5.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_box_breakout_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = BoxBreakoutFilterNode(BoxBreakoutFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_box_breakout_params_validation():
    # box_period >= 2
    with pytest.raises(Exception):
        BoxBreakoutFilterNode.Params(box_period=1)
    # breakout_pct >= 0
    with pytest.raises(Exception):
        BoxBreakoutFilterNode.Params(breakout_pct=-1)


# ---------- VolumeSurgeFilterNode ----------


def test_volume_surge_metadata():
    assert VolumeSurgeFilterNode.category == NodeCategory.FILTER
    assert VolumeSurgeFilterNode.type_name == "volume_surge_filter"


def test_volume_surge_passes_ticker_with_surge(reference_time):
    # avg_period=3, multiplier=3.0
    # 직전 3일 평균 거래량 = 100, 기준일 거래량 = 350 → 350 >= 100 * 3 = 300 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 100, 100, 100, 100],
            highs=[100, 100, 100, 100, 100],
            lows=[100, 100, 100, 100, 100],
            volumes=[100, 100, 100, 100, 350],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params(avg_period=3, multiplier=3.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_volume_surge_filters_out_no_surge(reference_time):
    # 직전 3일 평균 = 100, 기준일 = 250 → 250 < 100 * 3 = 300 → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100] * 5,
            highs=[100] * 5,
            lows=[100] * 5,
            volumes=[100, 100, 100, 100, 250],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params(avg_period=3, multiplier=3.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]  # 컬럼 보존


def test_volume_surge_mixed_tickers(reference_time):
    # 005930: 급증 통과 / 000660: 미달 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100] * 5,
            highs=[100] * 5,
            lows=[100] * 5,
            volumes=[100, 100, 100, 100, 400],
        )
        + _ohlcv_rows(
            "000660",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100] * 5,
            highs=[100] * 5,
            lows=[100] * 5,
            volumes=[200, 200, 200, 200, 250],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )

    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params(avg_period=3, multiplier=3.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_volume_surge_skips_tickers_with_insufficient_data(reference_time):
    # avg_period=3이면 4일 데이터 필요. 3일만 → skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 100, 100],
            highs=[100, 100, 100],
            lows=[100, 100, 100],
            volumes=[100, 100, 9999],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params(avg_period=3, multiplier=3.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_volume_surge_skips_zero_avg_volume(reference_time):
    # 직전 3일 평균이 0 (거래정지 등)이면 multiplier 비교 무의미 → skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100] * 5,
            highs=[100] * 5,
            lows=[100] * 5,
            volumes=[0, 0, 0, 0, 1000],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params(avg_period=3, multiplier=3.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0


# ---------- MovingAverageSlopeFilterNode ----------

_SLOPE_DATES = ["2026-05-08", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]


def test_moving_average_slope_passes_rising_blocks_falling(reference_time):
    # ma_period=3, slope_period=2: 3일 이동평균이 2일 전보다 높으면(우상향) 통과.
    # A: 꾸준히 상승 → MA 우상향 → 통과 / B: 꾸준히 하락 → MA 하락 → 탈락
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", _SLOPE_DATES, closes=[100, 101, 102, 103, 104],
            highs=[100, 101, 102, 103, 104], lows=[100, 101, 102, 103, 104],
        )
        + _ohlcv_rows(
            "B", _SLOPE_DATES, closes=[104, 103, 102, 101, 100],
            highs=[104, 103, 102, 101, 100], lows=[104, 103, 102, 101, 100],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = MovingAverageSlopeFilterNode(
        MovingAverageSlopeFilterNode.Params(ma_period=3, slope_period=2, min_slope_pct=0.0)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"A"}


def test_moving_average_slope_blocks_flat(reference_time):
    # 종가 평평 → MA 변화율 0 → min_slope_pct=0 초과 못 함 → 탈락 (횡보 보류)
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _SLOPE_DATES, closes=[100] * 5, highs=[100] * 5, lows=[100] * 5)
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = MovingAverageSlopeFilterNode(
        MovingAverageSlopeFilterNode.Params(ma_period=3, slope_period=2, min_slope_pct=0.0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_moving_average_slope_respects_threshold(reference_time):
    # 완만한 우상향: 변화율 ≈ 0.995%. 임계 0%면 통과, 5%면 탈락.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", _SLOPE_DATES, closes=[100, 100.5, 101, 101.5, 102],
            highs=[100, 100.5, 101, 101.5, 102], lows=[100, 100.5, 101, 101.5, 102],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    out_low = MovingAverageSlopeFilterNode(
        MovingAverageSlopeFilterNode.Params(ma_period=3, slope_period=2, min_slope_pct=0.0)
    ).run([df_in], ctx)
    out_high = MovingAverageSlopeFilterNode(
        MovingAverageSlopeFilterNode.Params(ma_period=3, slope_period=2, min_slope_pct=5.0)
    ).run([df_in], ctx)
    assert list(out_low["ticker"]) == ["A"]
    assert len(out_high) == 0


def test_moving_average_slope_skips_insufficient_data(reference_time):
    # ma_period=3, slope_period=2 → 과거 MA에 종가 5개 필요. 4개만 → 탈락.
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "A", ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 101, 102, 103], highs=[100, 101, 102, 103], lows=[100, 101, 102, 103],
        )
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = MovingAverageSlopeFilterNode(
        MovingAverageSlopeFilterNode.Params(ma_period=3, slope_period=2, min_slope_pct=0.0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_moving_average_slope_empty_input(reference_time):
    fake = _FakeDataSource(
        pd.DataFrame(columns=["ticker", "date", "open", "high", "low", "close", "volume"])
    )
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(columns=["ticker"])

    node = MovingAverageSlopeFilterNode(MovingAverageSlopeFilterNode.Params())
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_moving_average_slope_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = MovingAverageSlopeFilterNode(MovingAverageSlopeFilterNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_moving_average_slope_metadata():
    assert MovingAverageSlopeFilterNode.category == NodeCategory.FILTER
    assert MovingAverageSlopeFilterNode.type_name == "moving_average_slope_filter"


# ---------- PriceVsMovingAverageFilterNode ----------

_PVMA_DATES = ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]


def test_price_vs_ma_below_passes_close_under_ma(reference_time):
    # ma_period=3, direction=below: 기준일 종가 < 3일 이동평균 → 통과(20일선 이탈).
    # A: 종가 90 < MA(100+100+90)/3=96.67 → 통과 / B: 종가 100 > MA(90+90+100)/3=93.33 → 탈락
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _PVMA_DATES, closes=[100, 100, 100, 90],
                    highs=[100, 100, 100, 90], lows=[100, 100, 100, 90])
        + _ohlcv_rows("B", _PVMA_DATES, closes=[90, 90, 90, 100],
                      highs=[90, 90, 90, 100], lows=[90, 90, 90, 100])
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = PriceVsMovingAverageFilterNode(
        PriceVsMovingAverageFilterNode.Params(ma_period=3, direction="below")
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"A"}


def test_price_vs_ma_above_passes_close_over_ma(reference_time):
    # direction=above: 종가 > MA → 통과 (below tracer의 반대)
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", _PVMA_DATES, closes=[90, 90, 90, 100],
                    highs=[90, 90, 90, 100], lows=[90, 90, 90, 100])
        + _ohlcv_rows("B", _PVMA_DATES, closes=[100, 100, 100, 90],
                      highs=[100, 100, 100, 90], lows=[100, 100, 100, 90])
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}, {"ticker": "B"}])

    node = PriceVsMovingAverageFilterNode(
        PriceVsMovingAverageFilterNode.Params(ma_period=3, direction="above")
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"A"}


def test_price_vs_ma_skips_insufficient_data(reference_time):
    # ma_period=3 → 종가 3개 필요. 2개만 → 탈락.
    ohlcv = pd.DataFrame(
        _ohlcv_rows("A", ["2026-05-13", "2026-05-14"], closes=[100, 90],
                    highs=[100, 90], lows=[100, 90])
    )
    fake = _FakeDataSource(ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "A"}])

    node = PriceVsMovingAverageFilterNode(
        PriceVsMovingAverageFilterNode.Params(ma_period=3, direction="below")
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_price_vs_ma_empty_input(reference_time):
    fake = _FakeDataSource(
        pd.DataFrame(columns=["ticker", "date", "open", "high", "low", "close", "volume"])
    )
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(columns=["ticker"])

    node = PriceVsMovingAverageFilterNode(PriceVsMovingAverageFilterNode.Params())
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_price_vs_ma_raises_when_no_data_source():
    df_in = pd.DataFrame([{"ticker": "A"}])
    node = PriceVsMovingAverageFilterNode(PriceVsMovingAverageFilterNode.Params())
    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_price_vs_ma_metadata():
    assert PriceVsMovingAverageFilterNode.category == NodeCategory.FILTER
    assert PriceVsMovingAverageFilterNode.type_name == "price_vs_ma_filter"


def test_volume_surge_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = VolumeSurgeFilterNode(VolumeSurgeFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_volume_surge_params_validation():
    # avg_period >= 2
    with pytest.raises(Exception):
        VolumeSurgeFilterNode.Params(avg_period=1)
    # multiplier > 1
    with pytest.raises(Exception):
        VolumeSurgeFilterNode.Params(multiplier=1.0)


# ---------- ForeignNetBuyFilterNode ----------


def _investor_rows(
    ticker: str,
    dates: list[str],
    foreign: list[int],
    institution: list[int] | None = None,
) -> list[dict]:
    if institution is None:
        institution = [0] * len(dates)
    return [
        {
            "ticker": ticker,
            "date": pd.Timestamp(d),
            "foreign_net_buy": f,
            "institution_net_buy": i,
        }
        for d, f, i in zip(dates, foreign, institution)
    ]


def test_foreign_net_buy_metadata():
    assert ForeignNetBuyFilterNode.category == NodeCategory.FILTER
    assert ForeignNetBuyFilterNode.type_name == "foreign_net_buy_filter"


def test_foreign_net_buy_passes_ticker_with_consecutive_buying(reference_time):
    # consecutive_days=3, min_amount=0
    # 기준일 포함 직전 3일 [05-12, 05-13, 05-14] 외국인 모두 양수 → 통과
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[-100_000_000, -50_000_000, 100_000_000, 200_000_000, 150_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_foreign_net_buy_filters_out_when_streak_breaks(reference_time):
    # 직전 3일 중 하루(05-13)가 순매도 → 연속 끊김 → 제외
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[100_000_000, 100_000_000, 100_000_000, -50_000_000, 100_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_foreign_net_buy_filters_out_zero_day(reference_time):
    # min_amount=0이라도 net=0인 날은 "순매수 아님" → 연속 깨짐 → 제외
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[100_000_000, 0, 100_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_foreign_net_buy_filters_out_below_min_amount(reference_time):
    # 외국인은 매일 양수지만 min_amount=1억원 미달 → 제외
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[50_000_000, 60_000_000, 40_000_000],  # 모두 1억 미만
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=100_000_000)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_foreign_net_buy_mixed_tickers(reference_time):
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[100_000_000, 200_000_000, 150_000_000],
        )
        + _investor_rows(
            "000660",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[100_000_000, -50_000_000, 100_000_000],  # 13일 순매도
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
        ]
    )

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_foreign_net_buy_skips_tickers_with_insufficient_data(reference_time):
    # consecutive_days=3 필요한데 2일치만 → skip
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-13", "2026-05-14"],
            foreign=[100_000_000, 100_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = ForeignNetBuyFilterNode(
        ForeignNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_foreign_net_buy_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = ForeignNetBuyFilterNode(ForeignNetBuyFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_foreign_net_buy_params_validation():
    # consecutive_days >= 1
    with pytest.raises(Exception):
        ForeignNetBuyFilterNode.Params(consecutive_days=0)
    # min_amount >= 0
    with pytest.raises(Exception):
        ForeignNetBuyFilterNode.Params(min_amount=-1)


# ---------- InstitutionNetBuyFilterNode ----------


def test_institution_net_buy_metadata():
    assert InstitutionNetBuyFilterNode.category == NodeCategory.FILTER
    assert InstitutionNetBuyFilterNode.type_name == "institution_net_buy_filter"


def test_institution_net_buy_passes_ticker_with_consecutive_buying(reference_time):
    # 기준일 포함 직전 3일 institution 모두 양수 → 통과
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[-100_000_000, -50_000_000, -20_000_000],  # 외국인은 매도 (영향 없음)
            institution=[100_000_000, 200_000_000, 150_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = InstitutionNetBuyFilterNode(
        InstitutionNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_institution_net_buy_filters_out_when_streak_breaks(reference_time):
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[0, 0, 0],
            institution=[100_000_000, -50_000_000, 100_000_000],  # 중간 매도
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = InstitutionNetBuyFilterNode(
        InstitutionNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_institution_net_buy_filters_out_below_min_amount(reference_time):
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            foreign=[0, 0, 0],
            institution=[50_000_000, 60_000_000, 40_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = InstitutionNetBuyFilterNode(
        InstitutionNetBuyFilterNode.Params(consecutive_days=3, min_amount=100_000_000)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_institution_net_buy_skips_tickers_with_insufficient_data(reference_time):
    investor = pd.DataFrame(
        _investor_rows(
            "005930",
            ["2026-05-13", "2026-05-14"],
            foreign=[0, 0],
            institution=[100_000_000, 100_000_000],
        )
    )
    fake = _FakeDataSource(investor=investor)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = InstitutionNetBuyFilterNode(
        InstitutionNetBuyFilterNode.Params(consecutive_days=3, min_amount=0)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_institution_net_buy_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = InstitutionNetBuyFilterNode(InstitutionNetBuyFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_institution_net_buy_params_validation():
    with pytest.raises(Exception):
        InstitutionNetBuyFilterNode.Params(consecutive_days=0)
    with pytest.raises(Exception):
        InstitutionNetBuyFilterNode.Params(min_amount=-1)


# ---------- MovingAverageAlignedFilterNode ----------


def test_moving_average_aligned_metadata():
    assert MovingAverageAlignedFilterNode.category == NodeCategory.FILTER
    assert MovingAverageAlignedFilterNode.type_name == "moving_average_aligned_filter"


def test_moving_average_aligned_passes_uptrend(reference_time):
    # short=2, mid=3, long=5
    # closes [80,90,100,110,120] → MA2=115, MA3=110, MA5=100 → 115>110>100 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[80, 90, 100, 110, 120],
            highs=[80, 90, 100, 110, 120],
            lows=[80, 90, 100, 110, 120],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = MovingAverageAlignedFilterNode(
        MovingAverageAlignedFilterNode.Params(short=2, mid=3, long=5)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_moving_average_aligned_filters_out_downtrend(reference_time):
    # 하락 추세: closes [120,110,100,90,80] → MA2=85, MA3=90, MA5=100 → 역배열 → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[120, 110, 100, 90, 80],
            highs=[120, 110, 100, 90, 80],
            lows=[120, 110, 100, 90, 80],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = MovingAverageAlignedFilterNode(
        MovingAverageAlignedFilterNode.Params(short=2, mid=3, long=5)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_moving_average_aligned_filters_out_partial_alignment(reference_time):
    # short < mid (단기가 중기보다 낮음) → 제외
    # closes [80,100,90,110,100]
    #   MA2 = (110+100)/2 = 105
    #   MA3 = (90+110+100)/3 = 100
    #   MA5 = (80+100+90+110+100)/5 = 96
    # short(105) > mid(100) > long(96) ✓ → 사실 정배열. 다른 데이터로.
    # closes [100, 100, 100, 110, 90]
    #   MA2 = (110+90)/2 = 100
    #   MA3 = (100+110+90)/3 = 100
    # short == mid → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[100, 100, 100, 110, 90],
            highs=[100, 100, 100, 110, 90],
            lows=[100, 100, 100, 110, 90],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = MovingAverageAlignedFilterNode(
        MovingAverageAlignedFilterNode.Params(short=2, mid=3, long=5)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_moving_average_aligned_skips_insufficient_data(reference_time):
    # long=5인데 4일치 → skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[80, 90, 100, 110],
            highs=[80, 90, 100, 110],
            lows=[80, 90, 100, 110],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = MovingAverageAlignedFilterNode(
        MovingAverageAlignedFilterNode.Params(short=2, mid=3, long=5)
    )
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_moving_average_aligned_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = MovingAverageAlignedFilterNode(MovingAverageAlignedFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_moving_average_aligned_params_validation():
    # short >= 1
    with pytest.raises(Exception):
        MovingAverageAlignedFilterNode.Params(short=0, mid=20, long=60)
    # short < mid < long 강제
    with pytest.raises(Exception):
        MovingAverageAlignedFilterNode.Params(short=20, mid=10, long=60)
    with pytest.raises(Exception):
        MovingAverageAlignedFilterNode.Params(short=5, mid=60, long=20)
    # 같으면 안됨
    with pytest.raises(Exception):
        MovingAverageAlignedFilterNode.Params(short=10, mid=10, long=60)


# ---------- NDayHighFilterNode ----------


def test_n_day_high_metadata():
    assert NDayHighFilterNode.category == NodeCategory.FILTER
    assert NDayHighFilterNode.type_name == "n_day_high_filter"


def test_n_day_high_passes_ticker_at_new_high(reference_time):
    # period=4, tolerance=0
    # 직전 4일 [05-10..05-13] high.max = 100
    # 기준일 05-14 close = 105 → 105 >= 100 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[95, 90, 92, 88, 105],
            highs=[100, 95, 95, 90, 110],
            lows=[90, 85, 88, 85, 100],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node = NDayHighFilterNode(NDayHighFilterNode.Params(period=4, tolerance_pct=0.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_n_day_high_filters_out_below_high(reference_time):
    # 직전 4일 high.max = 100, 기준일 close = 95 → 미달 → 제외
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[95, 90, 92, 88, 95],
            highs=[100, 95, 95, 90, 96],
            lows=[90, 85, 88, 85, 92],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])

    node = NDayHighFilterNode(NDayHighFilterNode.Params(period=4, tolerance_pct=0.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "name"]


def test_n_day_high_with_tolerance_passes_near_high(reference_time):
    # 직전 4일 high.max = 100, 기준일 close = 96
    # tolerance=5 → 100 * 0.95 = 95, 96 >= 95 → 통과
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[95, 90, 92, 88, 96],
            highs=[100, 95, 95, 90, 97],
            lows=[90, 85, 88, 85, 94],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = NDayHighFilterNode(NDayHighFilterNode.Params(period=4, tolerance_pct=5.0))
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_n_day_high_skips_insufficient_data(reference_time):
    # period=4 → 5일치 데이터 필요 (직전 4일 + 기준일). 3일치만 → skip
    ohlcv = pd.DataFrame(
        _ohlcv_rows(
            "005930",
            ["2026-05-12", "2026-05-13", "2026-05-14"],
            closes=[90, 95, 200],
            highs=[90, 95, 210],
            lows=[85, 90, 195],
        )
    )
    fake = _FakeDataSource(ohlcv=ohlcv)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}])

    node = NDayHighFilterNode(NDayHighFilterNode.Params(period=4, tolerance_pct=0.0))
    out = node.run([df_in], ctx)
    assert len(out) == 0


def test_n_day_high_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = NDayHighFilterNode(NDayHighFilterNode.Params())

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_n_day_high_params_validation():
    with pytest.raises(Exception):
        NDayHighFilterNode.Params(period=1)
    with pytest.raises(Exception):
        NDayHighFilterNode.Params(tolerance_pct=-1.0)


# ---------- MarketCapRangeFilterNode ----------


def test_market_cap_range_metadata():
    assert MarketCapRangeFilterNode.category == NodeCategory.FILTER
    assert MarketCapRangeFilterNode.type_name == "market_cap_range_filter"


def test_market_cap_range_passes_in_range(reference_time):
    # 1조 ≤ 시총 ≤ 10조 범위
    market_cap = pd.DataFrame(
        [
            {"ticker": "005930", "market_cap": 5_000_000_000_000},  # 5조 → 통과
            {"ticker": "000660", "market_cap": 500_000_000_000},  # 0.5조 → 미달
            {"ticker": "035420", "market_cap": 50_000_000_000_000},  # 50조 → 초과
        ]
    )
    fake = _FakeDataSource(market_cap=market_cap)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자"},
            {"ticker": "000660", "name": "SK하이닉스"},
            {"ticker": "035420", "name": "NAVER"},
        ]
    )

    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(
            min_marketcap=1_000_000_000_000,  # 1조
            max_marketcap=10_000_000_000_000,  # 10조
        )
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_market_cap_range_min_only(reference_time):
    market_cap = pd.DataFrame(
        [
            {"ticker": "005930", "market_cap": 5_000_000_000_000},
            {"ticker": "000660", "market_cap": 50_000_000_000_000},
            {"ticker": "035420", "market_cap": 500_000_000_000},  # 미달
        ]
    )
    fake = _FakeDataSource(market_cap=market_cap)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930"},
            {"ticker": "000660"},
            {"ticker": "035420"},
        ]
    )

    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(min_marketcap=1_000_000_000_000, max_marketcap=None)
    )
    out = node.run([df_in], ctx)
    assert set(out["ticker"]) == {"005930", "000660"}


def test_market_cap_range_max_only(reference_time):
    market_cap = pd.DataFrame(
        [
            {"ticker": "005930", "market_cap": 5_000_000_000_000},
            {"ticker": "000660", "market_cap": 50_000_000_000_000},  # 초과
        ]
    )
    fake = _FakeDataSource(market_cap=market_cap)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame([{"ticker": "005930"}, {"ticker": "000660"}])

    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(min_marketcap=None, max_marketcap=10_000_000_000_000)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_market_cap_range_skips_missing_market_cap(reference_time):
    # market_cap에 없는 ticker는 skip (조회 실패)
    market_cap = pd.DataFrame([{"ticker": "005930", "market_cap": 5_000_000_000_000}])
    fake = _FakeDataSource(market_cap=market_cap)
    ctx = ExecutionContext(data_source=fake, reference_time=reference_time)
    df_in = pd.DataFrame(
        [
            {"ticker": "005930"},
            {"ticker": "999999"},  # 시총 데이터 없음
        ]
    )

    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(min_marketcap=1_000_000_000_000, max_marketcap=None)
    )
    out = node.run([df_in], ctx)
    assert list(out["ticker"]) == ["005930"]


def test_market_cap_range_raises_when_no_data_source(reference_time):
    df_in = pd.DataFrame([{"ticker": "005930"}])
    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(min_marketcap=1_000_000_000_000)
    )

    with pytest.raises(RuntimeError, match="DataSource"):
        node.run([df_in], ExecutionContext())


def test_market_cap_range_params_validation():
    # min, max 모두 None이면 noop이라 사용자 실수 → 에러
    with pytest.raises(Exception):
        MarketCapRangeFilterNode.Params(min_marketcap=None, max_marketcap=None)
    # min > max 모순
    with pytest.raises(Exception):
        MarketCapRangeFilterNode.Params(
            min_marketcap=10_000_000_000_000, max_marketcap=1_000_000_000_000
        )
    # 음수 ge=0
    with pytest.raises(Exception):
        MarketCapRangeFilterNode.Params(min_marketcap=-1)


class _PointInTimeDataSource(DataSource):
    """get_ohlcv·get_listed_shares만 제공 — get_market_cap은 베이스 Template Method.

    같은 종목이 reference_time에 따라 다른 시총을 갖는지(point-in-time) 검증용.
    """

    def __init__(self, ohlcv: pd.DataFrame, shares: dict[str, int]):
        self._ohlcv = ohlcv
        self._shares = shares

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)]
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": t, "listed_shares": self._shares[t]}
                for t in tickers
                if t in self._shares
            ],
            columns=["ticker", "listed_shares"],
        )

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):  # pragma: no cover
        raise NotImplementedError


def test_market_cap_range_uses_point_in_time_value():
    # 같은 종목·같은 필터인데 reference_time 시점의 시총으로 판정 (look-ahead 수정 검증).
    # 발행주식수 100만주 고정 — 2022 종가 100만원→시총 1조, 2024 종가 500만원→시총 5조.
    ohlcv = pd.DataFrame(
        [
            {"ticker": "005930", "date": pd.Timestamp("2022-06-02"),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 1_000_000.0, "volume": 1},
            {"ticker": "005930", "date": pd.Timestamp("2024-06-03"),
             "open": 1.0, "high": 1.0, "low": 1.0, "close": 5_000_000.0, "volume": 1},
        ]
    )
    fake = _PointInTimeDataSource(ohlcv, shares={"005930": 1_000_000})
    df_in = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    node = MarketCapRangeFilterNode(
        MarketCapRangeFilterNode.Params(min_marketcap=3_000_000_000_000)  # 3조
    )

    out_2022 = node.run(
        [df_in], ExecutionContext(data_source=fake, reference_time=date(2022, 6, 2))
    )
    out_2024 = node.run(
        [df_in], ExecutionContext(data_source=fake, reference_time=date(2024, 6, 3))
    )

    # 2022 시총 1조 < 3조 → 탈락 / 2024 시총 5조 ≥ 3조 → 통과
    assert list(out_2022["ticker"]) == []
    assert list(out_2024["ticker"]) == ["005930"]
