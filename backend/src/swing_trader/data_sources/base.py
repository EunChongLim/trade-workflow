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
    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        """N개 종목의 일별 OHLCV을 long form으로 반환.

        컬럼: ``ticker``, ``date``, ``open``, ``high``, ``low``, ``close``, ``volume``.
        """

    @abstractmethod
    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        """N개 종목의 일별 외국인/기관 순매수 금액을 long form으로 반환.

        컬럼: ``ticker``, ``date``, ``foreign_net_buy``, ``institution_net_buy``.
        금액 단위는 원. 매수 > 매도면 양수, 반대면 음수.
        """

    @abstractmethod
    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        """N개 종목의 기준일 시가총액을 반환.

        컬럼: ``ticker``, ``market_cap``. 단위는 원. ``reference_date=None``이면 최신.
        """

    @abstractmethod
    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        """N개 ticker의 종목명을 반환. 컬럼: ``ticker``, ``name``.

        존재하지 않는 ticker는 결과에서 제외 (행 누락).
        """

    @abstractmethod
    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        """전체 시장 종목 리스트. 컬럼: ``ticker``, ``name``.

        ``include_kosdaq=False``면 KOSPI만, ``True``면 KOSPI + KOSDAQ.
        ``reference_date=None``이면 최신.
        """

    @abstractmethod
    def get_business_days(self, start: date, end: date) -> list[date]:
        """[start, end] 구간의 KRX 영업일을 오름차순 ``list[date]``로 반환.

        Backtest 시뮬레이션의 시점 순회와 진입/청산일 결정의 기반이 되는 캘린더.
        구현체는 KOSPI 지수 OHLCV의 거래일 인덱스를 권장 (휴장일 정확).
        """
