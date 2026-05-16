from abc import ABC, abstractmethod
from datetime import date

import pandas as pd

# 상장일 근사를 위한 OHLCV 조회 하한. KRX 전산 데이터가 이보다 이른 종목은
# 없으므로 "이 날 이후 첫 거래일 = 상장일 근사"가 성립한다.
_LISTING_LOOKBACK_START = date(1990, 1, 1)


class DataSource(ABC):
    """노드가 한국 주식 데이터를 가져올 때 통과하는 추상 seam.

    구현체는 ``KisDataSource`` (KIS Open API, ADR 0004) 하나이며
    ``CachedDataSource``가 디스크 캐시로 감싼다. 모든 메서드는 노드 데이터
    모델과 호환되는 DataFrame을 반환한다.

    ``reference_date``는 "기준 시점" — Live 모드는 ``None``(최신), Backtest 모드
    는 과거 시점을 명시한다. MVP 0에서는 ``None`` 경로만 사용한다.
    """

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
    def get_market_cap_size(self, tickers: list[str]) -> pd.DataFrame:
        """N개 ticker의 KRX 시가총액 규모를 반환. 컬럼: ``ticker``, ``cap_size``.

        ``cap_size`` ∈ {``"large"``, ``"mid"``, ``"small"``, ``""``(미분류)}.
        분류는 종목 마스터에 내장돼 시점 비의존(외부 시세 호출 없음). 마스터에
        없는 ticker는 결과에서 제외 (``get_ticker_names`` 누락 규약과 동일).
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

    def get_listing_dates(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        """N개 종목의 상장일(IPO) 근사를 반환. 컬럼: ``ticker``, ``listing_date``.

        정식 상장일 전용 조회가 없을 수 있으므로 **기본 구현은
        ``get_ohlcv``로 위임** — 충분히 이른 시점부터의 첫 거래일을 상장일로
        근사한다. 모든 어댑터가 ``get_ohlcv``만 구현하면 자동 동작하는 deep
        module이며, 정식 endpoint가 있는 어댑터는 이 메서드를 override한다.

        상장일을 판정할 수 없는 ticker(거래 이력 없음)는 결과에서 제외 —
        ``get_ticker_names``의 누락 규약과 동일. ``reference_date``는 OHLCV
        조회 상한(look-ahead 방지)이며 ``None``이면 ``date.today()``.
        """
        if not tickers:
            return pd.DataFrame(columns=["ticker", "listing_date"])
        end = reference_date if reference_date is not None else date.today()
        ohlcv = self.get_ohlcv(tickers, _LISTING_LOOKBACK_START, end)
        if len(ohlcv) == 0:
            return pd.DataFrame(columns=["ticker", "listing_date"])
        dates = pd.to_datetime(ohlcv["date"])
        earliest = (
            pd.DataFrame({"ticker": ohlcv["ticker"], "date": dates})
            .groupby("ticker", as_index=False)["date"]
            .min()
        )
        earliest["listing_date"] = earliest["date"].dt.date
        return earliest[["ticker", "listing_date"]].reset_index(drop=True)
