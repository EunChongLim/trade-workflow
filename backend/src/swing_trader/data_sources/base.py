from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta

import pandas as pd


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

    def get_intraday_ohlcv(
        self,
        tickers: list[str],
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        """N개 종목의 분봉 OHLCV를 long form으로 반환 (ADR 0014).

        컬럼: ``ticker``, ``ts``, ``open``, ``high``, ``low``, ``close``,
        ``volume``. **``ts`` = 봉 종료 시각(naive KST)** — "봉이 보인다 ⇔
        ts ≤ cutoff"가 look-ahead의 유일한 술어다. ``timeframe`` ∈
        {1m, 5m, 15m, 30m, 60m} — 원본은 1분봉이고 나머지는 리샘플 파생
        (``data_sources/intraday.py``).

        [start, end]는 ts 기준 폐구간. KIS 서버 보관(약 1년)을 넘는 과거
        요청은 ``IntradayHistoryLimitError``로 **명시 거부** — 조용한 절단은
        백테스트가 데이터 부재와 서버 한도를 구분 못 하게 한다.

        기본 구현은 ``NotImplementedError`` — ``get_listing_dates``와 동일
        trade-off(분봉을 쓰지 않는 테스트 mock의 일괄 파손 회피).
        """
        raise NotImplementedError

    @abstractmethod
    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        """N개 종목의 일별 외국인/기관 순매수 금액을 long form으로 반환.

        컬럼: ``ticker``, ``date``, ``foreign_net_buy``, ``institution_net_buy``.
        금액 단위는 원. 매수 > 매도면 양수, 반대면 음수.
        """

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        """N개 종목의 기준일 시가총액을 반환. 컬럼: ``ticker``, ``market_cap`` (원).

        시가총액 = (``reference_date`` 이하 마지막 거래일의) 수정종가 × 발행주식수.
        ``reference_date=None``이면 최신. 그 시점 가격 데이터가 없는 종목(상장 전·
        장기 거래정지)은 결과에서 제외한다.

        Template Method — ``get_ohlcv``와 ``get_listed_shares``의 합성이라 구현체가
        그 둘만 제공하면 동작한다(``CachedDataSource``는 캐시된 ``get_ohlcv``를
        자동 재활용). 발행주식수는 *현재* 값 — 수정주가가 흡수하는 액면분할·
        무상증자는 정확히 복원되고, 유상증자·자사주 등 비-분할 주식수 변동만
        잔차 오차로 남는다 (ADR 0004 "추가 — 2026-05-22").
        """
        if not tickers:
            return pd.DataFrame(columns=["ticker", "market_cap"])
        ref = reference_date if reference_date is not None else date.today()
        ohlcv = self.get_ohlcv(tickers, ref - timedelta(days=14), ref)
        shares = self.get_listed_shares(tickers)
        shares_by = dict(zip(shares["ticker"], shares["listed_shares"]))
        rows: list[dict] = []
        for ticker in tickers:
            group = ohlcv[ohlcv["ticker"] == ticker]
            n_shares = shares_by.get(ticker)
            if len(group) == 0 or n_shares is None:
                continue
            last_close = float(group.sort_values("date").iloc[-1]["close"])
            rows.append({"ticker": ticker, "market_cap": int(last_close * n_shares)})
        return pd.DataFrame(rows, columns=["ticker", "market_cap"])

    def get_listed_shares(self, tickers: list[str]) -> pd.DataFrame:
        """N개 종목의 발행주식수를 반환. 컬럼: ``ticker``, ``listed_shares``.

        ``get_market_cap`` Template Method가 시가총액 합성에 쓴다. KIS 어댑터는
        .mst 종목 마스터 내장 필드에서 조회(KIS HTTP 0회). 마스터에 없는 ticker는
        결과에서 제외. 기본 구현은 ``NotImplementedError`` — ``get_listing_dates``와
        동일하게, 시총을 쓰지 않는 테스트 mock의 일괄 파손을 피하기 위함.
        """
        raise NotImplementedError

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

    def get_listing_dates(self, tickers: list[str]) -> pd.DataFrame:
        """N개 종목의 상장일을 반환. 컬럼: ``ticker``, ``listing_date``.

        KIS 어댑터는 .mst 종목 마스터 내장 상장일자 필드를 사용하므로 KIS HTTP
        호출 0회. 마스터에 없거나 상장일자 파싱 불가한 ticker는 결과에서 제외
        (``get_ticker_names`` 누락 규약과 동일) — 호출 노드는 누락을 보수적
        탈락으로 처리.

        기본 구현은 ``NotImplementedError`` — abstractmethod로 강제하면 16개
        테스트 mock이 깨져 실용적 trade-off로 호출 시점 강제로 전환. 실제
        호출이 발생하는 ListedPeriodFilterNode 경로의 mock은 명시적으로
        override한다.
        """
        raise NotImplementedError

    def get_index_ohlcv(
        self, index_code: str, start: date, end: date
    ) -> pd.DataFrame:
        """KOSPI/KOSDAQ 등 *지수* 일별 OHLCV.

        컬럼: ``date``, ``open``, ``high``, ``low``, ``close``, ``volume``.
        ``ticker`` 컬럼 없음(지수는 단일). KIS 어댑터는 FHKUP03500100
        ``inquire-daily-indexchartprice``를 호출하며 ``index_code``는 KIS
        업종 코드(KOSPI=``"0001"``, KOSDAQ=``"1001"``). 시장 와이드 추세
        필터(``MarketTrendFilterNode``)가 사용한다.

        기본 구현은 ``NotImplementedError`` — ``get_listing_dates``와 동일한
        trade-off로 abstractmethod 미지정. 시장 추세 필터를 쓰지 않는 mock은
        override 불필요.
        """
        raise NotImplementedError

    def get_industry(self, tickers: list[str]) -> pd.DataFrame:
        """N개 종목의 KRX 업종 코드를 반환. 컬럼: ``ticker``, ``industry_code``.

        업종 코드 = ``.mst`` 내장 지수업종 분류(KOSPI 중분류 폴백 대분류) = KRX
        업종지수 코드라 ``get_index_ohlcv``에 그대로 넣어 그 업종지수 OHLCV를 조회한다.
        시점 비의존(외부 시세 호출 없음). 마스터에 없거나 미분류("")인 ticker는 결과에서
        제외(``get_ticker_names`` 누락 규약과 동일). ``SectorTrendFilterNode``(⑤)가 쓴다.

        기본 ``NotImplementedError`` — ``get_listing_dates``와 동일 trade-off(업종을
        쓰지 않는 mock의 일괄 파손 회피).
        """
        raise NotImplementedError

