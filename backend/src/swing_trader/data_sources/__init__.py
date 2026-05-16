"""swing-trader 데이터 소스 — KIS Open API 단독 (ADR 0004).

``DataSource`` 추상화 뒤에 ``KisDataSource`` 하나. ``CachedDataSource``가
디스크 캐시로 감싼다. (pykrx/FinanceDataReader는 스크래핑 취약성으로 폐기)
"""

from .base import DataSource
from .cached import CachedDataSource
from .errors import DataSourceError
from .kis.source import KisDataSource

__all__ = [
    "CachedDataSource",
    "DataSource",
    "DataSourceError",
    "KisDataSource",
]
