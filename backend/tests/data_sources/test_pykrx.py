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


# ─────────────────────────────────────────────────────────────────────
# get_ohlcv
# ─────────────────────────────────────────────────────────────────────


def _pykrx_ohlcv_frame(dates: list[str], rows: list[tuple]) -> pd.DataFrame:
    """pykrx의 반환 형태(한국어 컬럼 + DatetimeIndex)를 모사."""
    idx = pd.DatetimeIndex(pd.to_datetime(dates), name="날짜")
    df = pd.DataFrame(
        rows,
        index=idx,
        columns=["시가", "고가", "저가", "종가", "거래량", "거래대금", "등락률"],
    )
    return df


def test_get_ohlcv_single_ticker_long_form(monkeypatch):
    from pykrx import stock

    def fake_ohlcv(fromdate, todate, ticker, **kwargs):
        return _pykrx_ohlcv_frame(
            ["2026-05-01", "2026-05-02"],
            [
                (100.0, 110.0, 95.0, 105.0, 1000, 105000.0, 5.0),
                (105.0, 115.0, 100.0, 112.0, 2000, 224000.0, 6.7),
            ],
        )

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", fake_ohlcv)

    out = PyKrxDataSource().get_ohlcv(["005930"], date(2026, 5, 1), date(2026, 5, 2))

    assert list(out.columns) == ["ticker", "date", "open", "high", "low", "close", "volume"]
    assert list(out["ticker"]) == ["005930", "005930"]
    assert list(out["open"]) == [100.0, 105.0]
    assert list(out["close"]) == [105.0, 112.0]
    assert list(out["volume"]) == [1000, 2000]


def test_get_ohlcv_multi_ticker_concatenated(monkeypatch):
    from pykrx import stock

    captured: list[str] = []

    def fake_ohlcv(fromdate, todate, ticker, **kwargs):
        captured.append(ticker)
        return _pykrx_ohlcv_frame(
            ["2026-05-01"],
            [(100.0, 100.0, 100.0, 100.0, 10, 1000.0, 0.0)],
        )

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", fake_ohlcv)

    out = PyKrxDataSource().get_ohlcv(
        ["005930", "000660", "035420"], date(2026, 5, 1), date(2026, 5, 1)
    )

    assert captured == ["005930", "000660", "035420"]
    assert list(out["ticker"]) == ["005930", "000660", "035420"]


def test_get_ohlcv_reports_per_ticker_progress(monkeypatch):
    """종목 루프가 report_progress(done,total)를 호출해 진행을 알린다."""
    from pykrx import stock

    from swing_trader.nodes.progress import restore_sink, set_sink

    monkeypatch.setattr(
        stock,
        "get_market_ohlcv_by_date",
        lambda f, t, tk, **k: _pykrx_ohlcv_frame(
            ["2026-05-01"], [(100.0, 100.0, 100.0, 100.0, 10, 1000.0, 0.0)]
        ),
    )

    events: list[dict] = []
    prev = set_sink("nX", events.append, min_interval=0.0)  # 매 tick 발행
    try:
        PyKrxDataSource().get_ohlcv(
            ["005930", "000660", "035420"], date(2026, 5, 1), date(2026, 5, 1)
        )
    finally:
        restore_sink(prev)

    np_events = [e for e in events if e["type"] == "node_progress"]
    assert [e["done"] for e in np_events] == [1, 2, 3]
    assert all(e["total"] == 3 and e["node_id"] == "nX" for e in np_events)


def test_get_investor_net_buy_reports_per_ticker_progress(monkeypatch):
    import os

    from pykrx import stock

    from swing_trader.nodes.progress import restore_sink, set_sink

    monkeypatch.setenv("KRX_ID", "x")
    monkeypatch.setenv("KRX_PW", "y")

    def fake_inv(fromdate, todate, ticker, **k):
        idx = pd.DatetimeIndex(pd.to_datetime(["2026-05-01"]), name="날짜")
        return pd.DataFrame(
            [(100, 200)], index=idx, columns=["외국인합계", "기관합계"]
        )

    monkeypatch.setattr(stock, "get_market_trading_value_by_date", fake_inv)

    events: list[dict] = []
    prev = set_sink("inv", events.append, min_interval=0.0)
    try:
        PyKrxDataSource().get_investor_net_buy(
            ["005930", "000660"], date(2026, 5, 1), date(2026, 5, 1)
        )
    finally:
        restore_sink(prev)
    assert os.environ.get("KRX_ID") == "x"
    dones = [e["done"] for e in events if e["type"] == "node_progress"]
    assert dones == [1, 2]


def test_get_ohlcv_passes_yyyymmdd_range(monkeypatch):
    from pykrx import stock

    captured: dict = {}

    def fake_ohlcv(fromdate, todate, ticker, **kwargs):
        captured["range"] = (fromdate, todate)
        return _pykrx_ohlcv_frame(["2026-05-01"], [(1.0, 1.0, 1.0, 1.0, 1, 1.0, 0.0)])

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", fake_ohlcv)

    PyKrxDataSource().get_ohlcv(["005930"], date(2026, 5, 1), date(2026, 5, 31))

    assert captured["range"] == ("20260501", "20260531")


def test_get_ohlcv_empty_ticker_list_returns_empty_frame(monkeypatch):
    # pykrx 호출 0번이어야 함
    from pykrx import stock

    def must_not_be_called(*args, **kwargs):  # pragma: no cover
        raise AssertionError("pykrx must not be called for empty tickers")

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", must_not_be_called)

    out = PyKrxDataSource().get_ohlcv([], date(2026, 5, 1), date(2026, 5, 1))
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "date", "open", "high", "low", "close", "volume"]


def test_get_ohlcv_wraps_pykrx_error(monkeypatch):
    from pykrx import stock

    def boom(*args, **kwargs):
        raise RuntimeError("KRX timeout")

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", boom)

    with pytest.raises(DataSourceError) as exc_info:
        PyKrxDataSource().get_ohlcv(["005930"], date(2026, 5, 1), date(2026, 5, 1))
    assert exc_info.value.source == "pykrx"
    assert "get_ohlcv" in exc_info.value.query
    assert isinstance(exc_info.value.cause, RuntimeError)


# ─────────────────────────────────────────────────────────────────────
# 메모리 캐시 (인스턴스 단위)
# ─────────────────────────────────────────────────────────────────────


def test_get_kospi200_caches_per_reference_date(monkeypatch):
    from pykrx import stock

    call_count = {"index": 0, "name": 0}

    def fake_index(ticker, date=None, alternative=False):
        call_count["index"] += 1
        return ["005930"]

    def fake_name(ticker):
        call_count["name"] += 1
        return "삼성전자"

    monkeypatch.setattr(stock, "get_index_portfolio_deposit_file", fake_index)
    monkeypatch.setattr(stock, "get_market_ticker_name", fake_name)

    ds = PyKrxDataSource()
    ds.get_kospi200()
    ds.get_kospi200()  # 같은 reference_date → cache hit
    assert call_count["index"] == 1
    assert call_count["name"] == 1

    # 다른 reference_date는 분리되어 캐싱
    ds.get_kospi200(reference_date=date(2026, 3, 14))
    assert call_count["index"] == 2


def test_get_ohlcv_caches_per_ticker(monkeypatch):
    from pykrx import stock

    captured: list[str] = []

    def fake_ohlcv(fromdate, todate, ticker, **kwargs):
        captured.append(ticker)
        return _pykrx_ohlcv_frame(
            ["2026-05-01"],
            [(1.0, 1.0, 1.0, 1.0, 1, 1.0, 0.0)],
        )

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", fake_ohlcv)

    ds = PyKrxDataSource()
    start = date(2026, 5, 1)
    end = date(2026, 5, 1)
    ds.get_ohlcv(["005930", "000660"], start, end)
    ds.get_ohlcv(["000660", "035420"], start, end)  # 000660은 cache hit

    # 005930(1회) + 000660(1회) + 035420(1회) = 3
    assert captured == ["005930", "000660", "035420"]


def test_get_ohlcv_cache_key_includes_date_range(monkeypatch):
    from pykrx import stock

    captured: list[tuple] = []

    def fake_ohlcv(fromdate, todate, ticker, **kwargs):
        captured.append((ticker, fromdate, todate))
        return _pykrx_ohlcv_frame(
            ["2026-05-01"],
            [(1.0, 1.0, 1.0, 1.0, 1, 1.0, 0.0)],
        )

    monkeypatch.setattr(stock, "get_market_ohlcv_by_date", fake_ohlcv)

    ds = PyKrxDataSource()
    ds.get_ohlcv(["005930"], date(2026, 5, 1), date(2026, 5, 1))
    ds.get_ohlcv(["005930"], date(2026, 5, 2), date(2026, 5, 2))  # 다른 범위 → 재호출

    assert len(captured) == 2


# ─────────────────────────────────────────────────────────────────────
# get_business_days — KRX 영업일 캘린더 (KOSPI 지수 OHLCV 인덱스 활용)
# ─────────────────────────────────────────────────────────────────────


def _pykrx_index_ohlcv_frame(dates: list[str]) -> pd.DataFrame:
    """``stock.get_index_ohlcv_by_date`` 반환 형태를 모사."""
    idx = pd.DatetimeIndex(pd.to_datetime(dates), name="날짜")
    return pd.DataFrame(
        [(1.0, 1.0, 1.0, 1.0, 1, 1.0) for _ in dates],
        index=idx,
        columns=["시가", "고가", "저가", "종가", "거래량", "거래대금"],
    )


def test_get_business_days_returns_dates_from_kospi_index(monkeypatch):
    from pykrx import stock

    captured: dict = {}

    def fake_index_ohlcv(fromdate, todate, ticker, **kwargs):
        captured["args"] = (fromdate, todate, ticker)
        # 1월 1일(공휴일), 1월 2일(영업일), 1월 5일(월요일 영업일), 1월 6일(영업일)
        return _pykrx_index_ohlcv_frame(["2026-01-02", "2026-01-05", "2026-01-06"])

    monkeypatch.setattr(stock, "get_index_ohlcv_by_date", fake_index_ohlcv)

    out = PyKrxDataSource().get_business_days(date(2026, 1, 1), date(2026, 1, 7))

    assert out == [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    assert captured["args"] == ("20260101", "20260107", "1001")  # KOSPI 종합 지수


def test_get_business_days_caches_per_range(monkeypatch):
    from pykrx import stock

    call_count = {"n": 0}

    def fake_index_ohlcv(fromdate, todate, ticker, **kwargs):
        call_count["n"] += 1
        return _pykrx_index_ohlcv_frame(["2026-01-02"])

    monkeypatch.setattr(stock, "get_index_ohlcv_by_date", fake_index_ohlcv)

    ds = PyKrxDataSource()
    ds.get_business_days(date(2026, 1, 1), date(2026, 1, 7))
    ds.get_business_days(date(2026, 1, 1), date(2026, 1, 7))  # cache hit
    assert call_count["n"] == 1

    ds.get_business_days(date(2026, 1, 8), date(2026, 1, 14))  # 다른 범위
    assert call_count["n"] == 2


def test_get_business_days_wraps_error(monkeypatch):
    from pykrx import stock

    def boom(*args, **kwargs):
        raise RuntimeError("KRX timeout")

    monkeypatch.setattr(stock, "get_index_ohlcv_by_date", boom)

    with pytest.raises(DataSourceError) as exc_info:
        PyKrxDataSource().get_business_days(date(2026, 1, 1), date(2026, 1, 7))
    assert exc_info.value.source == "pykrx"
    assert "get_business_days" in exc_info.value.query


# ─────────────────────────────────────────────────────────────────────
# get_investor_net_buy — KRX 인증 + 종목별 fault tolerance
# ─────────────────────────────────────────────────────────────────────


def _pykrx_investor_frame(dates: list[str], rows: list[tuple]) -> pd.DataFrame:
    """``stock.get_market_trading_value_by_date`` 반환 형태(한국어 컬럼)."""
    idx = pd.DatetimeIndex(pd.to_datetime(dates), name="날짜")
    return pd.DataFrame(
        rows,
        index=idx,
        columns=["기관합계", "기타법인", "개인", "외국인합계", "전체"],
    )


def test_investor_missing_credentials_raises_clear_error(monkeypatch):
    """KRX_ID/KRX_PW 환경변수 없으면 첫 호출에서 명확한 안내 에러."""
    monkeypatch.delenv("KRX_ID", raising=False)
    monkeypatch.delenv("KRX_PW", raising=False)

    with pytest.raises(DataSourceError) as exc_info:
        PyKrxDataSource().get_investor_net_buy(
            ["005930"], date(2024, 12, 20), date(2024, 12, 26)
        )
    assert exc_info.value.source == "pykrx"
    assert "KRX_ID" in str(exc_info.value.cause)
    assert ".env" in str(exc_info.value.cause)


def test_investor_per_ticker_empty_response_skips_silently(monkeypatch):
    """한 ticker가 빈 응답이어도 다른 ticker 데이터는 정상 반환."""
    from pykrx import stock

    monkeypatch.setenv("KRX_ID", "fake_id")
    monkeypatch.setenv("KRX_PW", "fake_pw")

    def fake(fromdate, todate, ticker, **kwargs):
        if ticker == "999999":
            return pd.DataFrame()  # 빈 응답
        return _pykrx_investor_frame(
            ["2024-12-20"],
            [(100_000, 0, 0, 200_000, 0)],
        )

    monkeypatch.setattr(stock, "get_market_trading_value_by_date", fake)

    out = PyKrxDataSource().get_investor_net_buy(
        ["005930", "999999", "000660"],
        date(2024, 12, 20),
        date(2024, 12, 26),
    )
    # 005930 / 000660만 결과에 포함. 999999는 skip.
    assert set(out["ticker"]) == {"005930", "000660"}


def test_investor_all_empty_responses_returns_empty_frame(monkeypatch):
    """모든 ticker가 빈 응답이면 빈 DataFrame 반환 (예외 X)."""
    from pykrx import stock

    monkeypatch.setenv("KRX_ID", "fake_id")
    monkeypatch.setenv("KRX_PW", "fake_pw")
    monkeypatch.setattr(
        stock, "get_market_trading_value_by_date",
        lambda *a, **kw: pd.DataFrame(),
    )

    out = PyKrxDataSource().get_investor_net_buy(
        ["005930", "000660"], date(2024, 12, 20), date(2024, 12, 26)
    )
    assert len(out) == 0
    assert list(out.columns) == ["ticker", "date", "foreign_net_buy", "institution_net_buy"]
