from abc import ABC, abstractmethod
from datetime import date

import pandas as pd


class DataSource(ABC):
    """노드가 한국 주식 데이터를 가져올 때 통과하는 추상 seam.

    Phase 1 구현체는 ``PyKrxDataSource`` (pykrx + 메모리 캐시). Phase 2 실거래
    는 KIS Developers 기반 구현체로 교체된다. 모든 메서드는 노드 데이터 모델과
    호환되는 DataFrame을 반환한다.

    ``reference_date``는 "기준 시점" — Live 모드는 ``None``(최신), Backtest 모드
    는 과거 시점을 명시한다. MVP 0에서는 ``None`` 경로만 사용한다.
    """

    @abstractmethod
    def get_kospi200(self, reference_date: date | None = None) -> pd.DataFrame:
        """코스피200 구성 종목. 컬럼: ``ticker``, ``name``."""

    @abstractmethod
    def get_ohlcv(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        """N개 종목의 일별 OHLCV을 long form으로 반환.

        컬럼: ``ticker``, ``date``, ``open``, ``high``, ``low``, ``close``, ``volume``.
        """
