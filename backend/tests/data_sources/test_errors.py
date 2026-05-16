import pytest

from swing_trader.data_sources.errors import DataSourceError


def test_data_source_error_is_exception():
    with pytest.raises(DataSourceError, match="failed"):
        raise DataSourceError(source="kis", query="get_all_tickers")


def test_data_source_error_carries_context_without_cause():
    err = DataSourceError(source="kis", query="get_all_tickers(include_kosdaq=False)")
    assert err.source == "kis"
    assert err.query == "get_all_tickers(include_kosdaq=False)"
    assert err.cause is None
    rendered = str(err)
    assert "kis" in rendered
    assert "get_all_tickers" in rendered


def test_data_source_error_carries_cause():
    cause = RuntimeError("connection refused")
    err = DataSourceError(source="kis", query="get_ohlcv", cause=cause)
    assert err.cause is cause
    rendered = str(err)
    assert "connection refused" in rendered
