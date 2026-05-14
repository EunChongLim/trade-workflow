"""data_sources 패키지의 공개 API."""


def test_public_api_imports():
    from swing_trader.data_sources import (
        DataSource,
        DataSourceError,
        PyKrxDataSource,
    )

    assert issubclass(DataSourceError, Exception)
    assert issubclass(PyKrxDataSource, DataSource)
