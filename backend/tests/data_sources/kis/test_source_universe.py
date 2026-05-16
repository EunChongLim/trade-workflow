"""KisDataSource get_all_tickers / get_ticker_names / get_kospi200 — 마스터 기반."""

from __future__ import annotations

from swing_trader.data_sources.kis._master import MasterRow
from swing_trader.data_sources.kis.source import KisDataSource

_IDX = [
    MasterRow("005930", "삼성전자", "KOSPI", True, "S"),
    MasterRow("000660", "SK하이닉스", "KOSPI", True, "S"),
    MasterRow("123450", "코스피기타", "KOSPI", False, "S"),
    MasterRow("069500", "KODEX200", "KOSPI", False, "E"),  # ETF — 유니버스 제외
    MasterRow("035720", "카카오", "KOSDAQ", False, "S"),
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


def test_kospi200_uses_pykrx_constituents_with_master_names():
    """KOSPI200 구성은 pykrx 지수 deposit(단일 호출, 좁은 예외 — ADR 0004),
    이름은 KIS 마스터로 매핑. reference_date 통과(look-ahead 정확)."""
    seen = {}

    def fake_constituents(ref):
        seen["ref"] = ref
        return ["005930", "000660"]

    ds = KisDataSource(
        object(),
        cache_dir=None,
        master_loader=lambda: _IDX,
        kospi200_loader=fake_constituents,
    )
    from datetime import date

    out = ds.get_kospi200(reference_date=date(2026, 1, 2))
    assert list(out.columns) == ["ticker", "name"]
    assert dict(zip(out["ticker"], out["name"])) == {
        "005930": "삼성전자",
        "000660": "SK하이닉스",
    }
    assert seen["ref"] == date(2026, 1, 2)  # 시점 통과


def test_kospi200_loader_failure_raises_datasource_error():
    from swing_trader.data_sources.errors import DataSourceError

    def boom(ref):
        raise RuntimeError("KRX 지수 deposit 실패")

    ds = KisDataSource(
        object(), cache_dir=None,
        master_loader=lambda: _IDX, kospi200_loader=boom,
    )
    try:
        ds.get_kospi200()
        raised = False
    except DataSourceError as e:
        raised = e.query == "get_kospi200"
    assert raised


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
