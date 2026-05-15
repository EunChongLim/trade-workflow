"""FinanceDataReaderDataSource — monkeypatch로 fdr 호출 mock."""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.fdr import FinanceDataReaderDataSource


def _fake_kospi_listing() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Code": "000010", "Name": "기타", "Marcap": 100},
            {"Code": "005930", "Name": "삼성전자", "Marcap": 1_700_000},
            {"Code": "000660", "Name": "SK하이닉스", "Marcap": 1_400_000},
        ]
    )


def _fake_fdr_ohlcv(dates: list[str], closes: list[float]) -> pd.DataFrame:
    idx = pd.DatetimeIndex(pd.to_datetime(dates), name="Date")
    return pd.DataFrame(
        {
            "Open": closes,
            "High": [c + 1 for c in closes],
            "Low": [c - 1 for c in closes],
            "Close": closes,
            "Volume": [1000] * len(closes),
            "Change": [0.0] * len(closes),
        },
        index=idx,
    )


def test_get_kospi200_returns_top_marcap_with_ticker_and_name(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    monkeypatch.setattr(fdr_module.fdr, "StockListing", lambda market: _fake_kospi_listing())

    out = FinanceDataReaderDataSource().get_kospi200()

    # 시총 상위부터 정렬
    assert list(out["ticker"]) == ["005930", "000660", "000010"]
    assert list(out["name"]) == ["삼성전자", "SK하이닉스", "기타"]


def test_get_kospi200_caches(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    call_count = {"n": 0}

    def fake_listing(market):
        call_count["n"] += 1
        return _fake_kospi_listing()

    monkeypatch.setattr(fdr_module.fdr, "StockListing", fake_listing)

    ds = FinanceDataReaderDataSource()
    ds.get_kospi200()
    ds.get_kospi200()
    assert call_count["n"] == 1  # 캐시 hit


def test_get_kospi200_wraps_error(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    def boom(market):
        raise RuntimeError("network down")

    monkeypatch.setattr(fdr_module.fdr, "StockListing", boom)

    with pytest.raises(DataSourceError) as exc_info:
        FinanceDataReaderDataSource().get_kospi200()
    assert exc_info.value.source == "fdr"
    assert isinstance(exc_info.value.cause, RuntimeError)


def test_get_ohlcv_long_form(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    def fake_reader(ticker, start, end):
        return _fake_fdr_ohlcv(["2024-05-02", "2024-05-03"], [100, 105])

    monkeypatch.setattr(fdr_module.fdr, "DataReader", fake_reader)

    out = FinanceDataReaderDataSource().get_ohlcv(["005930"], date(2024, 5, 1), date(2024, 5, 3))
    assert list(out.columns) == [
        "ticker",
        "date",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    assert list(out["ticker"]) == ["005930", "005930"]
    assert list(out["close"]) == [100, 105]


def test_get_ohlcv_caches_per_ticker(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    captured: list[str] = []

    def fake_reader(ticker, start, end):
        captured.append(ticker)
        return _fake_fdr_ohlcv(["2024-05-02"], [100])

    monkeypatch.setattr(fdr_module.fdr, "DataReader", fake_reader)

    ds = FinanceDataReaderDataSource()
    start, end = date(2024, 5, 1), date(2024, 5, 3)
    ds.get_ohlcv(["005930", "000660"], start, end)
    ds.get_ohlcv(["000660", "035420"], start, end)

    assert captured == ["005930", "000660", "035420"]


def test_get_ohlcv_empty_returns_empty_frame(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    def must_not_be_called(*args, **kwargs):  # pragma: no cover
        raise AssertionError("fdr must not be called")

    monkeypatch.setattr(fdr_module.fdr, "DataReader", must_not_be_called)

    out = FinanceDataReaderDataSource().get_ohlcv([], date(2024, 5, 1), date(2024, 5, 3))
    assert len(out) == 0


def test_get_ohlcv_wraps_error(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    def boom(ticker, start, end):
        raise RuntimeError("fdr down")

    monkeypatch.setattr(fdr_module.fdr, "DataReader", boom)

    with pytest.raises(DataSourceError) as exc_info:
        FinanceDataReaderDataSource().get_ohlcv(["005930"], date(2024, 5, 1), date(2024, 5, 3))
    assert exc_info.value.source == "fdr"


# ─────────────────────────────────────────────────────────────────────
# get_business_days — KS11(KOSPI 지수) OHLCV 인덱스 활용
# ─────────────────────────────────────────────────────────────────────


def test_get_business_days_returns_dates_from_ks11(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    captured: dict = {}

    def fake_reader(ticker, start, end):
        captured["args"] = (ticker, start, end)
        return _fake_fdr_ohlcv(["2024-05-02", "2024-05-03", "2024-05-07"], [3500, 3520, 3540])

    monkeypatch.setattr(fdr_module.fdr, "DataReader", fake_reader)

    out = FinanceDataReaderDataSource().get_business_days(date(2024, 5, 1), date(2024, 5, 10))

    assert out == [date(2024, 5, 2), date(2024, 5, 3), date(2024, 5, 7)]
    assert captured["args"][0] == "KS11"


def test_get_business_days_caches(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    call_count = {"n": 0}

    def fake_reader(ticker, start, end):
        call_count["n"] += 1
        return _fake_fdr_ohlcv(["2024-05-02"], [3500])

    monkeypatch.setattr(fdr_module.fdr, "DataReader", fake_reader)

    ds = FinanceDataReaderDataSource()
    ds.get_business_days(date(2024, 5, 1), date(2024, 5, 10))
    ds.get_business_days(date(2024, 5, 1), date(2024, 5, 10))
    assert call_count["n"] == 1


def test_get_business_days_wraps_error(monkeypatch):
    from swing_trader.data_sources import fdr as fdr_module

    def boom(ticker, start, end):
        raise RuntimeError("fdr down")

    monkeypatch.setattr(fdr_module.fdr, "DataReader", boom)

    with pytest.raises(DataSourceError) as exc_info:
        FinanceDataReaderDataSource().get_business_days(date(2024, 5, 1), date(2024, 5, 10))
    assert exc_info.value.source == "fdr"
