"""data_sources 패키지의 공개 API (ADR 0004 — KIS 단독)."""


def test_public_api_imports():
    from swing_trader.data_sources import (
        CachedDataSource,
        DataSource,
        DataSourceError,
        KisDataSource,
    )

    assert issubclass(DataSourceError, Exception)
    assert issubclass(KisDataSource, DataSource)
    assert issubclass(CachedDataSource, DataSource)
