"""PyKrxDataSource는 외부 KRX 호출을 monkeypatch로 mock하여 검증한다."""

from datetime import date

import pandas as pd
import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.pykrx import PyKrxDataSource


# ─────────────────────────────────────────────────────────────────────
# get_kospi200
# ─────────────────────────────────────────────────────────────────────


def test_get_kospi200_returns_ticker_and_name(monkeypatch):
    from pykrx import stock

    captured: dict = {}

    def fake_index_portfolio(ticker: str, date: str | None = None, alternative: bool = False):
        captured["index_args"] = (ticker, date, alternative)
        return ["005930", "000660", "035420"]

    name_map = {
        "005930": "삼성전자",
        "000660": "SK하이닉스",
        "035420": "NAVER",
    }

    def fake_name(ticker: str) -> str:
        return name_map[ticker]

    monkeypatch.setattr(stock, "get_index_portfolio_deposit_file", fake_index_portfolio)
    monkeypatch.setattr(stock, "get_market_ticker_name", fake_name)

    ds = PyKrxDataSource()
    out = ds.get_kospi200()

    assert list(out.columns) == ["ticker", "name"]
    assert list(out["ticker"]) == ["005930", "000660", "035420"]
    assert list(out["name"]) == ["삼성전자", "SK하이닉스", "NAVER"]
    # KOSPI200 지수 코드 "1028"로 호출했는지
    assert captured["index_args"][0] == "1028"
    assert captured["index_args"][1] is None  # reference_date=None → date=None


def test_get_kospi200_passes_reference_date_as_yyyymmdd(monkeypatch):
    from pykrx import stock

    captured: dict = {}

    def fake_index_portfolio(ticker: str, date: str | None = None, alternative: bool = False):
        captured["date"] = date
        return ["005930"]

    monkeypatch.setattr(stock, "get_index_portfolio_deposit_file", fake_index_portfolio)
    monkeypatch.setattr(stock, "get_market_ticker_name", lambda t: "삼성전자")

    PyKrxDataSource().get_kospi200(reference_date=date(2026, 3, 14))

    assert captured["date"] == "20260314"


def test_get_kospi200_wraps_pykrx_error(monkeypatch):
    from pykrx import stock

    def boom(*args, **kwargs):
        raise RuntimeError("KRX server unavailable")

    monkeypatch.setattr(stock, "get_index_portfolio_deposit_file", boom)

    with pytest.raises(DataSourceError) as exc_info:
        PyKrxDataSource().get_kospi200()
    assert exc_info.value.source == "pykrx"
    assert "get_kospi200" in exc_info.value.query
    assert isinstance(exc_info.value.cause, RuntimeError)
