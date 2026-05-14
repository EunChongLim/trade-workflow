import pytest

from swing_trader.data_sources.errors import DataSourceError


def test_data_source_error_is_exception():
    with pytest.raises(DataSourceError, match="failed"):
        raise DataSourceError(source="pykrx", query="get_kospi200")


def test_data_source_error_carries_context_without_cause():
    err = DataSourceError(source="pykrx", query="get_kospi200(reference_date=None)")
    assert err.source == "pykrx"
    assert err.query == "get_kospi200(reference_date=None)"
    assert err.cause is None
    rendered = str(err)
    assert "pykrx" in rendered
    assert "get_kospi200" in rendered


def test_data_source_error_carries_cause():
    cause = RuntimeError("connection refused")
    err = DataSourceError(source="pykrx", query="get_ohlcv", cause=cause)
    assert err.cause is cause
    rendered = str(err)
    assert "connection refused" in rendered
