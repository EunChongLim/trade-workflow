"""KisDataSource get_all_tickers / get_ticker_names / get_market_cap_size — 마스터 기반."""

from __future__ import annotations

from datetime import date

from swing_trader.data_sources.kis._master import MasterRow
from swing_trader.data_sources.kis.source import KisDataSource

_IDX = [
    MasterRow("005930", "삼성전자", "KOSPI", "S", "large", date(1975, 6, 11), 5_846_278_000, "0013"),
    MasterRow("000660", "SK하이닉스", "KOSPI", "S", "large", date(1996, 12, 26), 712_702_000, "0013"),
    MasterRow("123450", "코스피기타", "KOSPI", "S", "small", date(2010, 1, 4), 50_000_000, "0021"),
    MasterRow("069500", "KODEX200", "KOSPI", "E", "", date(2002, 10, 14), None, ""),  # ETF — 유니버스/업종 제외
    MasterRow("035720", "카카오", "KOSDAQ", "S", "mid", date(2017, 7, 10), 440_000_000, ""),
]


def _ds():
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return _IDX

    ds = KisDataSource(object(), cache_dir=None, master_loader=loader)
    return ds, calls


def test_all_tickers_kospi_only_and_with_kosdaq():
    ds, _ = _ds()
    only = ds.get_all_tickers(include_kosdaq=False)
    assert set(only["ticker"]) == {"005930", "000660", "123450"}
    assert "069500" not in set(only["ticker"])  # ETF(비ST) 제외
    both = ds.get_all_tickers(include_kosdaq=True)
    assert set(both["ticker"]) == {"005930", "000660", "123450", "035720"}
    assert list(only.columns) == ["ticker", "name"]


def test_ticker_names_filters_and_excludes_unknown():
    ds, _ = _ds()
    out = ds.get_ticker_names(["005930", "ZZZZZZ", "035720"])
    assert dict(zip(out["ticker"], out["name"])) == {
        "005930": "삼성전자",
        "035720": "카카오",
    }
    assert len(ds.get_ticker_names([])) == 0


def test_market_cap_size_from_master_excludes_unknown():
    ds, _ = _ds()
    out = ds.get_market_cap_size(["005930", "123450", "ZZZZZZ"])
    assert dict(zip(out["ticker"], out["cap_size"])) == {
        "005930": "large",
        "123450": "small",
    }
    assert list(out.columns) == ["ticker", "cap_size"]
    assert len(ds.get_market_cap_size([])) == 0


def test_industry_from_master_excludes_unknown_and_unclassified():
    ds, _ = _ds()
    out = ds.get_industry(["005930", "000660", "069500", "ZZZZZZ"])
    # 005930/000660=0013(전기전자). 069500=ETF(업종 "")·ZZZZZZ=마스터 미상 → 제외.
    assert dict(zip(out["ticker"], out["industry_code"])) == {
        "005930": "0013",
        "000660": "0013",
    }
    assert list(out.columns) == ["ticker", "industry_code"]
    assert len(ds.get_industry([])) == 0


def test_listed_shares_from_master_excludes_none_and_unknown():
    ds, _ = _ds()
    out = ds.get_listed_shares(["005930", "069500", "ZZZZZZ"])
    # 069500은 listed_shares=None(파싱 불가) → 제외, ZZZZZZ는 마스터 부재 → 제외
    assert dict(zip(out["ticker"], out["listed_shares"])) == {"005930": 5_846_278_000}
    assert list(out.columns) == ["ticker", "listed_shares"]
    assert len(ds.get_listed_shares([])) == 0


def test_master_loaded_once_per_instance():
    ds, calls = _ds()
    ds.get_all_tickers(include_kosdaq=True)
    ds.get_ticker_names(["005930"])
    ds.get_all_tickers(include_kosdaq=False)
    assert calls["n"] == 1  # 인스턴스 단위 1회 로드


def test_missing_master_config_raises_clear_error():
    from swing_trader.data_sources.errors import DataSourceError

    ds = KisDataSource(object(), cache_dir=None, master_loader=None)
    try:
        ds.get_all_tickers(include_kosdaq=False)
        raised = False
    except DataSourceError as e:
        raised = "master" in e.query
    assert raised
