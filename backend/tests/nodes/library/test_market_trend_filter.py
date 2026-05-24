"""MarketTrendFilterNode 테스트.

시장 와이드 추세(지수 close vs MA) 조건이 충족되면 입력 DataFrame을 그대로
통과, 불충족이면 빈 DataFrame 반환. 종목 단위 분기 없음.
"""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources import DataSource
from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.filters import MarketTrendFilterNode


class _FakeDataSource(DataSource):
    def __init__(self, index_ohlcv: dict[str, pd.DataFrame] | None = None):
        self._index_ohlcv = index_ohlcv
        self.index_calls: list[tuple[str, date, date]] = []

    def get_ohlcv(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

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

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        self.index_calls.append((index_code, start, end))
        if self._index_ohlcv is None or index_code not in self._index_ohlcv:
            return pd.DataFrame(
                columns=["date", "open", "high", "low", "close", "volume"]
            )
        df = self._index_ohlcv[index_code].copy()
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].copy()


def _index_frame(closes: dict[str, float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp(d),
                "open": c,
                "high": c,
                "low": c,
                "close": c,
                "volume": 100000,
            }
            for d, c in closes.items()
        ]
    )


def _input_df(tickers: list[str]) -> pd.DataFrame:
    return pd.DataFrame([{"ticker": t} for t in tickers])


@pytest.fixture
def reference_time():
    return date(2026, 5, 14)


def test_metadata():
    assert MarketTrendFilterNode.category == NodeCategory.FILTER
    assert MarketTrendFilterNode.type_name == "market_trend_filter"


def test_passes_input_when_kospi_above_ma(reference_time):
    # ma_period=3, direction=above. 직전 3일 close = [2400, 2410, 2420] → MA=2410.
    # 기준일(2026-05-14) close=2500 > 2410 → 통과
    idx = _index_frame(
        {
            "2026-05-11": 2400.0,
            "2026-05-12": 2410.0,
            "2026-05-13": 2420.0,
            "2026-05-14": 2500.0,
        }
    )
    fake = _FakeDataSource(index_ohlcv={"0001": idx})
    df = _input_df(["005930", "000660"])

    node = MarketTrendFilterNode(
        MarketTrendFilterNode.Params(index="KOSPI", ma_period=3, direction="above")
    )
    out = node._filter(
        df,
        ExecutionContext(data_source=fake, reference_time=reference_time),
    )
    assert list(out["ticker"]) == ["005930", "000660"]
    # KOSPI → 0001 매핑 확인
    assert fake.index_calls[0][0] == "0001"


def test_blocks_input_when_kospi_below_ma_with_above_direction(reference_time):
    # 기준일 close=2350 < MA(=2410) → above 조건 미충족 → 빈 df
    idx = _index_frame(
        {
            "2026-05-11": 2400.0,
            "2026-05-12": 2410.0,
            "2026-05-13": 2420.0,
            "2026-05-14": 2350.0,
        }
    )
    fake = _FakeDataSource(index_ohlcv={"0001": idx})
    df = _input_df(["005930"])

    node = MarketTrendFilterNode(
        MarketTrendFilterNode.Params(index="KOSPI", ma_period=3, direction="above")
    )
    out = node._filter(
        df, ExecutionContext(data_source=fake, reference_time=reference_time)
    )
    assert len(out) == 0
    assert list(out.columns) == list(df.columns)


def test_passes_input_when_kosdaq_below_ma_with_below_direction(reference_time):
    # below direction — 약세장 진입 신호. KOSDAQ=1001 매핑 검증
    idx = _index_frame(
        {
            "2026-05-11": 850.0,
            "2026-05-12": 845.0,
            "2026-05-13": 840.0,
            "2026-05-14": 800.0,  # below MA(=845)
        }
    )
    fake = _FakeDataSource(index_ohlcv={"1001": idx})
    df = _input_df(["035720"])

    node = MarketTrendFilterNode(
        MarketTrendFilterNode.Params(index="KOSDAQ", ma_period=3, direction="below")
    )
    out = node._filter(
        df, ExecutionContext(data_source=fake, reference_time=reference_time)
    )
    assert list(out["ticker"]) == ["035720"]
    assert fake.index_calls[0][0] == "1001"


def test_empty_input_returns_empty_immediately(reference_time):
    fake = _FakeDataSource(index_ohlcv={})
    node = MarketTrendFilterNode(MarketTrendFilterNode.Params(index="KOSPI"))

    out = node._filter(
        _input_df([]),
        ExecutionContext(data_source=fake, reference_time=reference_time),
    )
    assert len(out) == 0
    # 빈 입력은 지수 호출 자체를 skip
    assert fake.index_calls == []


def test_insufficient_index_data_blocks_input(reference_time):
    # ma_period=10인데 지수 데이터가 2일치만 → 차단 (안전 기본값)
    idx = _index_frame(
        {"2026-05-13": 2400.0, "2026-05-14": 2500.0}
    )
    fake = _FakeDataSource(index_ohlcv={"0001": idx})
    df = _input_df(["005930"])

    node = MarketTrendFilterNode(
        MarketTrendFilterNode.Params(index="KOSPI", ma_period=10, direction="above")
    )
    out = node._filter(
        df, ExecutionContext(data_source=fake, reference_time=reference_time)
    )
    assert len(out) == 0


def test_raises_when_no_data_source(reference_time):
    node = MarketTrendFilterNode(MarketTrendFilterNode.Params(index="KOSPI"))
    with pytest.raises(RuntimeError, match="data_source"):
        node._filter(
            _input_df(["005930"]),
            ExecutionContext(data_source=None, reference_time=reference_time),
        )


def test_params_validation():
    # ma_period >= 2
    with pytest.raises(Exception):
        MarketTrendFilterNode.Params(index="KOSPI", ma_period=1)
    # index 라벨은 KOSPI/KOSDAQ만 허용
    with pytest.raises(Exception):
        MarketTrendFilterNode.Params(index="NASDAQ")  # type: ignore[arg-type]
    # direction은 above/below만 허용
    with pytest.raises(Exception):
        MarketTrendFilterNode.Params(index="KOSPI", direction="sideways")  # type: ignore[arg-type]


def test_ma_excludes_current_day_close(reference_time):
    # MA는 *직전* ma_period일. 기준일 close는 비교 대상이지 평균에 포함되지 않음.
    # ma_period=3. 직전 3일=[2400,2410,2420] → MA=2410. 기준일 close=2415>2410 통과.
    # 만약 MA가 기준일 포함이면 평균=(2400+2410+2420+2415)/4=2411.25 — 미세 차이로 구분 어려움.
    # 명확한 검증: 직전 평균=2410, 기준일 close=2411 → 통과해야 함 (평균 정확히 직전 N일)
    idx = _index_frame(
        {
            "2026-05-11": 2400.0,
            "2026-05-12": 2410.0,
            "2026-05-13": 2420.0,
            "2026-05-14": 2411.0,
        }
    )
    fake = _FakeDataSource(index_ohlcv={"0001": idx})
    df = _input_df(["005930"])

    node = MarketTrendFilterNode(
        MarketTrendFilterNode.Params(index="KOSPI", ma_period=3, direction="above")
    )
    out = node._filter(
        df, ExecutionContext(data_source=fake, reference_time=reference_time)
    )
    # 2411 > 2410 → 통과
    assert len(out) == 1
