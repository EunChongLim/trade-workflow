"""Backtest 메타 노드 — 시점 재실행 기반 매매 시뮬레이션.

ADR 0001 (메타 노드) + ADR 0003 (매매 규칙은 Backtest 파라미터로 통합).


시뮬레이션 모델
- 시점 순회: ``business_days[start_date..end_date]``를 ``interval`` 영업일 간격으로 방문.
  각 방문일 ``t``에서 sub-pipeline을 ``reference_time=t``로 재실행해 발굴 후보를 얻는다.
- 진입: 후보를 ``sort_by_column`` 내림차순으로 정렬한 뒤 ``max_positions - 보유 수``만큼만
  대기열에 올린다. 실제 진입은 ``t``의 다음 영업일 OHLCV로 ``entry_rule``에 따라 결정.
- 청산: 매 영업일 보유 중인 모든 포지션의 OHLCV를 보고 first-trigger 우선순위로 체크
  (``stop_loss`` > ``take_profit`` > ``time``). ``end_date``까지 청산 못 하면 그 날
  종가로 ``end_of_data`` 강제청산.
- 창(window): 시뮬은 ``[start_date, end_date]`` **밖으로 나가지 않는다** — 신규 진입도
  청산도 곡선도 그 안에서 끝난다. 지표는 전부 이 곡선에서 파생되므로 화면이 말하는
  기간과 숫자가 재는 기간이 같다 (ADR 0011).
- 거래내역: 기본 컬럼 + entry 시점의 ``score_*`` 컬럼 보존.
"""

from __future__ import annotations

import logging
import math
import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
from pydantic import Field, model_validator

from .bars import BarKey, session_bars
from .base import ExecutionContext, ParamsBase
from .progress import (
    raise_if_cancelled,
    report_daily_node_counts,
    report_partial_trades,
    report_progress,
)
from .rule_engine import (
    Bar,
    EntryFillIntent,
    EntryRule,
    ExitIntent,
    ExitReason,
    decide_entry,
    decide_exit,
    select_entries,
)

logger = logging.getLogger(__name__)

# 연율화 기준 영업일 수 (KRX 기준 관행값).
_TRADING_DAYS_PER_YEAR = 252
# metrics 스키마 버전 — 신·구를 섞어 비교하지 못하게 하는 표식. 이 필드가 없는
# 기록은 v1(이벤트축 산술합·실현 기준 MDD)이다.
#   v2 = 일별 MTM 곡선 기반 정직 지표.
#   v3 = v2 + **선언 창 준수**. v2 기록은 정의는 v3와 같지만 ``end_date``를
#        최대 60일(+hold_days) 넘겨 매매·계측했다 — 잰 *기간*이 다르므로 같은
#        자로 잰 값이 아니다. 버퍼 길이가 hold_days에 딸려 있어 v2끼리도 창이
#        서로 다를 수 있다 (ADR 0011 개정 2026-08-19).
_METRICS_VERSION = 3
# 기본 벤치마크 = 코스피 지수 (KIS 업종 코드). MarketTrendFilterNode와 동일 체계.
DEFAULT_BENCHMARK_TICKER = "0001"

_TRADE_BASE_COLUMNS = [
    "ticker",
    "name",
    "entry_date",
    "entry_price",
    "exit_date",
    "exit_price",
    "hold_days",
    "return_pct",
    "exit_reason",
]


class BacktestParams(ParamsBase):
    start_date: date = Field(
        description="시뮬레이션 시작 영업일. 이 날부터 발굴을 시작한다 (YYYY-MM-DD).",
    )
    end_date: date = Field(
        description=(
            "시뮬레이션 종료 영업일 — 창이 닫히는 날 (start_date 이상). 발굴·타점·"
            "신규 진입이 이 날을 넘지 않고, 이 날까지 청산되지 않은 보유는 종가로 "
            "강제청산(end_of_data)된다. 모든 지표가 이 창 안에서만 계산된다."
        ),
    )
    max_positions: int = Field(
        ge=1,
        description="동시에 보유할 최대 종목 수. 발굴 후보가 더 많으면 상위만 균등 매수.",
    )
    interval: int = Field(
        default=1,
        ge=1,
        description="발굴 주기(영업일). 1이면 매 영업일, 5면 5영업일마다 발굴.",
    )
    entry_rule: EntryRule = Field(
        default="next_day_open",
        description=(
            "매수 시점 규칙. next_day_open=발굴 다음날 시가, "
            "next_day_close=다음날 종가, limit_price=지정가(entry_limit_pct 필요)."
        ),
    )
    entry_limit_pct: float | None = Field(
        default=None,
        description=(
            "지정가 매수 기준 비율. entry_rule=limit_price일 때만 사용 "
            "(예: -0.02면 다음날 시가 대비 -2% 도달 시 매수)."
        ),
    )
    hold_days: int | None = Field(
        default=None,
        ge=1,
        description=(
            "보유 영업일 수 경과 시 청산(시간 청산). "
            "손절·익절·보유일 중 최소 하나는 설정해야 함."
        ),
    )
    stop_loss_pct: float | None = Field(
        default=None,
        gt=0,
        description="손절 비율. 진입가 대비 이만큼 하락하면 청산 (예: 0.1 = -10%).",
    )
    take_profit_pct: float | None = Field(
        default=None,
        gt=0,
        description="익절 비율. 진입가 대비 이만큼 상승하면 청산 (예: 0.2 = +20%).",
    )
    account_stop_pct: float | None = Field(
        default=None,
        gt=0,
        description=(
            "계좌 차단기(손절 3겹 ③). 한 종목 평가손실이 계좌 총자산의 이 비율에 "
            "도달하면 종가 청산 (예: 0.1 = 계좌 10%). initial_capital 설정 시에만 "
            "동작(자본 의존). 미설정이면 off (ADR 0008 슬라이스 4)."
        ),
    )
    sort_by_column: str | None = Field(
        default=None,
        description=(
            "발굴 후보 정렬 기준 컬럼(내림차순). 미지정이면 입력 순서. "
            "max_positions를 넘으면 이 기준 상위만 진입 (예: score_volume)."
        ),
    )
    initial_capital: float | None = Field(
        default=None,
        gt=0,
        description=(
            "초기 자본금(원). 설정하면 원화 손익·잔고·기말자산과 일별 자산곡선을 "
            "추가로 계산. 미설정이면 퍼센트 결과만 (오늘과 동일)."
        ),
    )
    compounding: bool = Field(
        default=True,
        description=(
            "복리 여부. True면 청산 손익이 자본에 재투자되어 다음 매수 규모가 "
            "커지거나 줄어듦. False면 매 진입을 initial_capital/max_positions로 고정."
        ),
    )
    commission_pct: float = Field(
        default=0.00015,
        ge=0,
        description=(
            "위탁수수료율(분수). 매수·매도 체결금액 양방향에 적용. "
            "기본 0.00015 = 0.015% (2026 온라인 매매 평균)."
        ),
    )
    tax_pct: float = Field(
        default=0.0020,
        ge=0,
        description=(
            "증권거래세율(분수). 매도 시에만 적용. "
            "기본 0.0020 = 0.20% (2026 코스피·코스닥 기준)."
        ),
    )
    slippage_pct: float = Field(
        default=0.0,
        ge=0,
        description=(
            "슬리피지율(분수). 체결가를 매수 ×(1+s)·매도 ×(1−s)로 악화시킨다 "
            "(편도, 왕복 2회). 기본 0.0 = 미반영(이 저장소의 기존 검증 이력과 "
            "동일한 가정). 예: 0.001 = 편도 0.1%."
        ),
    )
    block_readd_same_day: bool = Field(
        default=False,
        description=(
            "같은 거래일에 퇴출된 종목의 당일 재등록·매수 금지 "
            "(처리순서 버그 수정 20-A). 기본 False=기존 동작 보존."
        ),
    )
    benchmark_ticker: str | None = Field(
        default=DEFAULT_BENCHMARK_TICKER,
        description=(
            "자산곡선에 병기할 벤치마크 지수 코드(KIS 업종 코드, 코스피=0001·"
            "코스닥=1001). None이면 벤치마크를 계산하지 않는다. 계측 전용 — "
            "매매 결정에 쓰이지 않는다."
        ),
    )

    # ── 봉 단위 (ADR 0014 후반부, S3b) ──────────────────────────────────
    timeframe: str = Field(
        default="D",
        description=(
            "실행 봉 단위. 'D'=일봉(하루 1스텝). 분봉 값은 스키마·엔진 격자가 "
            "준비돼 있으나 SUPPORTED_TIMEFRAMES(ADR 0013)가 열릴 때(S5)까지 "
            "실행이 거부된다."
        ),
    )
    hold_bars: int | None = Field(
        default=None,
        ge=1,
        description=(
            "보유 봉 수 경과 시 청산(시간 청산, 봉 단위). intraday용 — "
            "timeframe='D'에서는 hold_days를 쓰고 이 필드와 혼용 불가."
        ),
    )
    overnight: bool = Field(
        default=False,
        description=(
            "[intraday] 세션을 넘겨 보유할 것인가. False(기본)면 매 세션 마지막 "
            "봉 종가로 강제청산(end_of_session — 실제 봉 종가라 정직). "
            "timeframe='D'에서는 의미 없음(무시)."
        ),
    )

    @model_validator(mode="after")
    def _validate(self) -> "BacktestParams":
        if (
            self.hold_days is None
            and self.hold_bars is None
            and self.stop_loss_pct is None
            and self.take_profit_pct is None
        ):
            raise ValueError(
                "BacktestParams: must set at least one exit rule "
                "(hold_days / hold_bars / stop_loss_pct / take_profit_pct)"
            )
        if self.hold_days is not None and self.hold_bars is not None:
            raise ValueError(
                "BacktestParams: hold_days(일봉)와 hold_bars(봉)는 혼용 불가 — "
                "timeframe에 맞는 하나만 설정하라"
            )
        if self.timeframe == "D" and self.hold_bars is not None:
            raise ValueError(
                "BacktestParams: timeframe='D'에서는 hold_days를 사용하라 "
                "(hold_bars는 intraday 전용)"
            )
        if self.entry_rule == "limit_price" and self.entry_limit_pct is None:
            raise ValueError(
                "BacktestParams: entry_rule='limit_price' requires entry_limit_pct"
            )
        if self.end_date < self.start_date:
            raise ValueError("BacktestParams: end_date must be >= start_date")
        return self


@dataclass
class _Position:
    ticker: str
    name: str | None
    entry_date: date
    entry_price: float
    # 진입 봉 (S3b) — 시간 원자. "같은 봉 진입·청산 금지" 가드의 비교 대상.
    # 일봉에선 (entry_date, 0)이라 기존 날짜 비교와 정확히 동치.
    entry_bar: BarKey = BarKey(date.min, 0)
    score_cols: dict[str, Any] = field(default_factory=dict)
    # 자본금 레이어 활성 시에만 채워짐 (initial_capital 설정)
    shares: int = 0
    invested: float = 0.0


def _day_close(ds, ticker: str, d: date) -> float | None:
    """해당 영업일 종가 (MTM·강제청산용). 데이터 없으면 None.

    단일봉 경로 — ``_DayClosePrices``의 적재 구간 밖 폴백으로만 남는다.
    """
    ohlcv = ds.get_ohlcv([ticker], d, d)
    if len(ohlcv) == 0:
        return None
    return float(ohlcv.iloc[0]["close"])


class _DayClosePrices:
    """런당 종가 프리페치 — 티커별로 **한 번** 받아 (ticker, date)→종가로 들고 있는다.

    일별 MTM 곡선은 영업일 × 보유종목마다 종가를 묻는데, 그 요청이 그대로
    ``get_ohlcv([t], d, d)``로 나가면 ``CachedDataSource``가 매번 티커 parquet
    **파일 전체**를 읽고 단일 IO 뮤텍스를 통과한다(메모이제이션 없음). 3년·보유
    3종이면 ~2,200회 전체 파일 읽기 — 곡선이라는 *계측*이 주력 워크플로인
    백테스트의 IO를 지배한다.

    적재 정책(보수적): **그 티커가 처음 필요해진 날부터 시뮬 캘린더 끝까지**.
    - 발굴 결과가 시점마다 달라지므로 "전 구간 전 종목 선적재"는 하지 않는다.
      보유가 생긴 티커만, 생긴 시점에 잔여 구간을 한 번 받는다.
    - 상한이 ``business_days[-1]``(= 시뮬이 실제로 걷는 마지막 영업일)이라
      프리페치가 시뮬 구간을 넘지 않는다. 캘린더 자체가 ``ds.get_business_days``
      산출이라 ``CutoffDataSource``의 cutoff가 이미 반영돼 있고, 조회도 같은
      ``ds``를 그대로 타므로 cutoff를 우회하지 않는다 — **look-ahead 위협면 0**.
      (적재는 범위지만 조회는 항상 그날 키 1개다. 판정 함수가 미래 봉을 받는
      경로는 생기지 않는다.)
    - 적재 구간 밖 질의(하한 이전 날짜 등)는 원 경로 ``_day_close``로 폴백해
      캐시가 답을 지어내지 않게 한다.
    """

    def __init__(self, ds, calendar_end: date) -> None:
        self._ds = ds
        self._end = calendar_end
        self._closes: dict[tuple[str, date], float] = {}
        self._loaded: dict[str, tuple[date, date]] = {}

    def close(self, ticker: str, d: date) -> float | None:
        loaded = self._loaded.get(ticker)
        if loaded is None and d <= self._end:
            self._load(ticker, d)
            loaded = self._loaded.get(ticker)
        if loaded is not None and loaded[0] <= d <= loaded[1]:
            return self._closes.get((ticker, d))
        return _day_close(self._ds, ticker, d)

    def _load(self, ticker: str, start: date) -> None:
        ohlcv = self._ds.get_ohlcv([ticker], start, self._end)
        for _, row in ohlcv.iterrows():
            bar_date = pd.Timestamp(row["date"]).date()
            self._closes[(ticker, bar_date)] = float(row["close"])
        self._loaded[ticker] = (start, self._end)


@dataclass
class _CapitalBook:
    """initial_capital 설정 시 현금계좌·일별 MTM 자산곡선 추적.

    None이면(미설정) 호출부에서 자본금 로직 전체를 건너뛰어 % 모델이 오늘과
    바이트 동일하게 동작한다.

    두 basis의 자[尺] 차이(고지): 여기 ``_equity``는 보유분을 ``주수 × 종가``로
    평가한다 — 아직 팔지 않았으므로 매도 수수료·세금을 미리 빼지 않는 *실제
    계좌 평가액*이다. 반면 ``_SlotBook``은 미실현분에도 ``_net_return``(왕복
    비용 반영)을 쓴다. 그래서 같은 시나리오라도 두 basis의 MDD·샤프가 왕복비용
    (≈0.2%p) 만큼 체계적으로 어긋난다. **통일하지 않는다**: ``_equity``는
    ``decide_qty``(복리 사이징)와 계좌 차단기 임계의 입력이라 여기를 건드리면
    거래 자체가 바뀐다(절대 제약 위반). 슬롯 basis는 확정분과 미실현분을 같은
    자로 재는 게 우선이고, 자본 basis는 계좌 진실이 우선 — 둘은 서로 다른
    질문에 답하며 ``equity_basis``로 구분해 노출된다.
    """

    initial: float
    compounding: bool
    commission: float
    tax: float
    cash: float
    peak: float
    curve: list[dict[str, Any]] = field(default_factory=list)

    def _equity(
        self, open_positions: list[_Position], prices: "_DayClosePrices", d: date
    ) -> float:
        total = self.cash
        for p in open_positions:
            close = prices.close(p.ticker, d)
            total += p.shares * (close if close is not None else p.entry_price)
        return total

    def size_and_buy(
        self,
        entry_price: float,
        open_positions: list[_Position],
        prices: "_DayClosePrices",
        d: date,
        max_positions: int,
        size_multiplier: float = 1.0,
    ) -> tuple[int, float]:
        """진입 1건 사이징 + 매수(현금 차감). (shares, invested) 반환, 0이면 skip.

        sizing 공식은 rule_engine.decide_qty 공유 — 백테스트·실테스트가 같은
        결정을 내리도록 ADR 0005(개정 2026-05-20) 정합. 어댑터는 자본 출처만
        제공(시뮬 equity vs KIS balance). ``size_multiplier``는 변동성 반비례
        비중 배율(ADR 0008 슬라이스 4) — 균등몫에 곱한다(기본 1.0=균등).
        """
        from .rule_engine import decide_qty

        equity = (
            self._equity(open_positions, prices, d)
            if self.compounding
            else self.initial
        )
        shares = decide_qty(
            equity=equity,
            cash=self.cash,
            entry_price=entry_price,
            max_positions=max_positions,
            commission_pct=self.commission,
            size_multiplier=size_multiplier,
        )
        if shares < 1:
            return 0, 0.0
        unit = entry_price * (1.0 + self.commission)
        self.cash -= shares * unit
        return shares, shares * entry_price

    def sell(self, pos: _Position, exit_price: float) -> float:
        proceeds = pos.shares * exit_price * (1.0 - self.commission - self.tax)
        self.cash += proceeds
        return proceeds - pos.shares * pos.entry_price * (1.0 + self.commission)

    def record_day(
        self, d: date, open_positions: list[_Position], prices: "_DayClosePrices"
    ) -> None:
        equity = self._equity(open_positions, prices, d)
        self.peak = max(self.peak, equity)
        drawdown = (equity - self.peak) / self.peak if self.peak > 0 else 0.0
        self.curve.append(
            {
                "date": d.isoformat(),
                "equity": equity,
                # 슬롯 곡선과 같은 키·스키마 — 프론트가 basis로 분기하지 않게
                "cumulative_return": (
                    equity / self.initial - 1.0 if self.initial > 0 else 0.0
                ),
                "drawdown": drawdown,
            }
        )


@dataclass
class _SlotBook:
    """자본 레이어(``initial_capital``) 미설정 시의 일별 MTM 자산곡선.

    슬롯 균등 분할(``max_positions``) 가정: 슬롯 하나가 포트폴리오의
    ``1/max_positions``, 포지션 없는 슬롯은 현금(기여 0). equity는 1.0에서
    출발한다(퍼센트 모델).

    - 청산된 포지션의 기여 = ``_net_return``(수수료·세금 반영) 확정값
    - 보유 포지션의 기여 = 그날 종가(``_day_close``)를 **"지금 팔면 얼마"**로
      환산한 MTM. 확정분과 같은 자로 재려고 여기에도 ``_net_return``을 쓰고,
      종가에 ``_sell_fill_price``(매도 슬리피지)까지 얹는다 — 셋 중 하나라도
      빠지면 청산 순간 곡선이 그만큼 아래로 점프하고(불연속) 보유 내내
      평가가 낙관 쪽으로 기운다. 종가 결손(거래정지 등)은 ``_CapitalBook``과
      같이 진입가로 폴백.

    자본 레이어가 켜지면 현금계좌 MTM(``_CapitalBook.curve``)이 진실원본이라
    이 곡선은 만들지 않는다.

    한계(고지): 슬롯 몫이 항상 초기 자산의 ``1/max_positions``라 손익이 다음
    베팅 규모로 재투자되지 않는다 — 이 곡선의 ``total_return``은 슬롯 단위
    합산이지 복리가 아니다. 진짜 복리는 ``initial_capital``을 설정해 자본
    레이어(현금·주수·차단기)를 켜야 나온다. 여기서 얻는 것은 *시간축*과
    *미실현 포함 평가*(MDD·일별 수익률 기반 지표)다.
    """

    max_positions: int
    commission: float
    tax: float
    slippage: float = 0.0
    realized: float = 0.0  # 청산 확정 기여 누적 (슬롯 분할 적용 전)
    peak: float = 1.0
    curve: list[dict[str, Any]] = field(default_factory=list)

    def add_realized(self, return_pct: float) -> None:
        self.realized += float(return_pct)

    def record_day(
        self, d: date, open_positions: list[_Position], prices: "_DayClosePrices"
    ) -> None:
        unrealized = 0.0
        for p in open_positions:
            close = prices.close(p.ticker, d)
            price = close if close is not None else p.entry_price
            # 미실현도 확정과 같은 자 — 종가를 매도 체결가로 환산한 뒤 비용 차감.
            # (자본 basis의 ``_CapitalBook._equity``는 반대로 시장가 MTM을 쓴다.
            #  거긴 실제 계좌 평가액이 진실이고 사이징·차단기의 입력이라 그렇다.)
            unrealized += _net_return(
                p.entry_price,
                _sell_fill_price(price, self.slippage),
                self.commission,
                self.tax,
            )
        equity = 1.0 + (self.realized + unrealized) / self.max_positions
        self.peak = max(self.peak, equity)
        drawdown = (equity - self.peak) / self.peak if self.peak > 0 else 0.0
        self.curve.append(
            {
                "date": d.isoformat(),
                "equity": equity,
                "cumulative_return": equity - 1.0,
                "drawdown": drawdown,
            }
        )


@dataclass
class _PendingEntry:
    ticker: str
    entry_bar: BarKey  # 차봉 진입 (S3b) — 일봉에선 다음 영업일과 동치
    score_cols: dict[str, Any]


class _BacktestEngine:
    """백테스트 sim 실행 어댑터 (ADR 0005). 공유 규칙 엔진의 결정을
    과거바 시뮬로 체결·집계한다. data_source 보장은 호출 노드 책임.
    """

    def run(
        self,
        params: BacktestParams,
        sub_runner,
        context: ExecutionContext,
    ) -> pd.DataFrame:
        ds = context.data_source

        # 영업일 캘린더 = **선언한 창 그 자체** ``[start_date, end_date]``.
        #
        # 예전엔 여기에 ``end_date + max(hold_days+60, 60)`` 일의 버퍼를 붙였다.
        # 의도는 "마지막 진입의 청산까지 관찰"이었지만 (a) 발굴만
        # ``visit_set``으로 막혀 있고 타점은 버퍼 구간에서도 돌아 **선언 기간
        # 밖 신규 진입**이 생겼고, (b) 버퍼 길이가 ``hold_days``에 따라 달라져
        # 같은 창을 선언한 A/B가 서로 다른 기간을 재는 문제가 있었다.
        # ``total_return``·``MDD``·``monthly_returns``·``drawdown_events``가 전부
        # 이 캘린더에서 파생되므로 창을 넘기면 화면의 "기간 …~…"이 거짓이 된다.
        #
        # 창을 닫으면 세 가지가 자동으로 정합한다: 마지막 영업일에 다음
        # 영업일이 없어 신규 예약이 만들어지지 않고(``_apply_timing``의 기존
        # 가드), 잔여 포지션은 마지막 영업일 종가로 ``end_of_data`` 강제청산
        # 되며, 곡선이 정확히 ``end_date``에서 끝난다. 창 밖의 청산은
        # *관찰하지 않은 것*이지 은폐가 아니다 — ``end_of_data`` 건수가 청산
        # 사유 분포에 그대로 드러난다.
        business_days = ds.get_business_days(params.start_date, params.end_date)
        if not business_days:
            return _empty_trades_df()

        # 봉 단위 파라미터 (S3b·S5) — ``params``는 BacktestParams 또는
        # TradeParams duck-type이다. TradeParams에는 이 필드들이 없다(노드
        # 표면 불리지 않기): **timeframe의 원천은 PipelineSpec**이고 Pipeline이
        # 컨텍스트로 전파한 값을 여기서 읽는다. BacktestParams(엔진 직접
        # 사용·테스트)의 비-D 명시는 그것을 우선한다.
        tf_param = getattr(params, "timeframe", None)
        self._timeframe: str = (
            tf_param if tf_param not in (None, "D") else (context.timeframe or "D")
        )
        self._hold_bars: int | None = getattr(params, "hold_bars", None)
        self._overnight: bool = bool(getattr(params, "overnight", False))
        if self._timeframe == "D" and self._hold_bars is not None:
            # 대칭 가드 — D에서 hold_bars가 조용히 무시되는 것도 같은 결함이다.
            raise ValueError(
                "timeframe 'D'(일봉)에서는 hold_bars(봉 수)가 실행되지 않습니다 "
                "— 시간 청산은 hold_days(영업일)를 쓰세요. hold_bars는 제거하세요."
            )
        if (
            self._timeframe != "D"
            and getattr(params, "hold_days", None) is not None
        ):
            # S6 라이브 발견: 실모델이 15m 스펙에 hold_days=1을 넣었고 엔진이
            # 조용히 무시했다 — 무시는 오독을 만든다. 명시 거부 + 교정법.
            raise ValueError(
                f"timeframe '{self._timeframe}'에서는 hold_days(영업일 단위)가 "
                "실행되지 않습니다 — 시간 청산은 hold_bars(봉 수)를 쓰세요 "
                "(예: 15m에서 hold_bars=12 ≈ 3시간). hold_days는 제거하세요."
            )

        # 실행 가능 timeframe 가드 (ADR 0013) — 엔진 격자는 준비돼 있어도
        # SUPPORTED_TIMEFRAMES가 열리기 전엔 실행하지 않는다 (가드가 능력보다
        # 먼저). Pipeline 검증이 먼저 걸러 주지만, 엔진 직접 호출 경로
        # (스크립트 등)도 같은 문으로 막는다. 지연 import — 순환 회피.
        from .pipeline import SUPPORTED_TIMEFRAMES, TIMEFRAME_LABELS

        if self._timeframe not in SUPPORTED_TIMEFRAMES:
            supported = ", ".join(
                f"{t}({TIMEFRAME_LABELS.get(t, t)})"
                for t in sorted(SUPPORTED_TIMEFRAMES)
            )
            raise ValueError(
                f"timeframe '{self._timeframe}'은 아직 백테스트 엔진이 실행하지 "
                f"않습니다. 현재 지원: {supported} (ADR 0013)."
            )

        # 종가 프리페치 — 일별 MTM이 영업일 × 보유종목마다 파일 전체를 읽던 것을
        # 티커당 1회로. 상한은 시뮬이 실제로 걷는 마지막 영업일(look-ahead 0).
        self._prices = _DayClosePrices(ds, business_days[-1])

        # 발굴 방문일 — 캘린더가 곧 선언 창이라 interval 솎기만 남는다.
        visit_set = set(business_days[:: params.interval])
        bday_index = {d: i for i, d in enumerate(business_days)}

        # 봉 격자 (S3b) — 시뮬이 걷는 시간 원자. 일봉이면 하루 1봉이라 기존
        # 영업일 순회와 동형(골든 런으로 증명). 역할별 이중 시간축: 발굴·퇴출은
        # 세션 마지막 봉(EOD 확정 판정 의미), 진입·청산·타점은 매 봉.
        bars = session_bars(business_days, self._timeframe)
        bar_index = {b: i for i, b in enumerate(bars)}
        bars_per_day = len(bars) // len(business_days)
        self._bar_index = bar_index
        self._bars_per_day = bars_per_day

        positions: list[_Position] = []
        pending: list[_PendingEntry] = []
        # watchlist — 발굴로 등록되어 타점·퇴출 전까지 시점 간 이월되는 매수
        # 후보 풀 (ADR 0008 슬라이스 1). 항목 = ticker/name/register_date/score_*.
        watchlist: list[dict[str, Any]] = []
        trades: list[dict[str, Any]] = []
        # 진단 funnel 누적기 — 발굴/타점 통과 연인원·슬롯부족·watchlist 크기.
        # 거래 레코드엔 없는 "진입량 병목" 계측 (성과 metrics와 분리).
        self._funnel: dict[str, Any] = {
            "discover_passes_total": 0,
            "timing_passes_total": 0,
            "slot_blocked_days": 0,
            "watchlist_sizes": [],
        }
        # 일별 노드 카운트 로그 — 이벤트(report)와 병행 누적해 결과 컬럼으로
        # 승격 (이력 재열람용, .scratch/history-monitor-merge/issues/01).
        self._daily_counts_log: list[dict[str, Any]] = []

        book: _CapitalBook | None = None
        if params.initial_capital is not None:
            book = _CapitalBook(
                initial=params.initial_capital,
                compounding=params.compounding,
                commission=params.commission_pct,
                tax=params.tax_pct,
                cash=params.initial_capital,
                peak=params.initial_capital,
            )
        # 자본 레이어가 꺼져 있어도 일별 MTM 곡선은 만든다 — 곡선의 진실성은
        # 자본금 설정 여부와 무관 (.scratch/product-benchmark/issues/01 A).
        slot_book: _SlotBook | None = (
            None
            if book is not None
            else _SlotBook(
                max_positions=params.max_positions,
                commission=params.commission_pct,
                tax=params.tax_pct,
                slippage=params.slippage_pct,
            )
        )
        # 일별 보유 슬롯 비율 — exposure(가동률) 지표의 표본.
        exposure_samples: list[float] = []

        def _realize(closed: list[dict[str, Any]]) -> None:
            """청산 확정분을 슬롯 곡선에 반영 (자본 레이어 활성 시 no-op)."""
            if slot_book is None:
                return
            for t in closed:
                slot_book.add_realized(t["return_pct"])

        total_days = len(business_days)
        for bar in bars:
            d = bar.day
            # 세션 마지막 봉 — 일봉이면 모든 봉이 이에 해당(하루 1봉이라 기존과
            # 동형). EOD 의미의 단계(발굴·퇴출·MTM·차단기)는 이 봉에서만 돈다.
            is_session_last = bar.seq == bars_per_day - 1
            # 협력적 중단 체크 — 매 봉마다 (단일 sink 채널)
            raise_if_cancelled(where=f"backtest day={d.isoformat()}")
            if bar.seq == 0:
                # 일자 진행 — 메타 노드의 진행 = 전체 진행(ADR 0001 진행 귀결).
                # 단일 채널, sink가 스로틀(첫/끝은 항상). unit='일'로 FE 단위 구분.
                report_progress(
                    bday_index[d] + 1, total_days, label=d.isoformat(), unit="일"
                )

            # 봉 1스텝 4역할 순서 (ADR 0008 §2.2의 봉 일반화): 진입(예약 체결) →
            # 청산 → [세션 마지막 봉: 차단기·MTM·퇴출·발굴] → 타점.

            # (A) 진입 처리 — 타점으로 예약된 pending 중 entry_bar == 이번 봉 진입.
            # intraday·overnight=False의 세션 마지막 봉 진입은 skip — 같은 봉에
            # 강제청산될 자리라 비용만 내는 왕복이고, 같은 봉 진입·청산 금지
            # 불변식과도 충돌한다 (ADR 0014 S5).
            skip_entries = (
                self._timeframe != "D" and not self._overnight and is_session_last
            )
            remaining_pending: list[_PendingEntry] = []
            for entry in pending:
                if entry.entry_bar != bar:
                    remaining_pending.append(entry)
                    continue
                if skip_entries:
                    report_partial_trades(
                        [
                            {
                                "action": "진입_skip",
                                "ticker": entry.ticker,
                                "name": _lookup_name(ds, entry.ticker),
                                "date": d.isoformat(),
                                "price": 0.0,
                                "qty": 0,
                                "reason": "end_of_session",
                            }
                        ]
                    )
                    continue
                pos = self._open_position(
                    entry, bar, ds, params, book, positions
                )
                if pos is not None:
                    positions.append(pos)
            pending = remaining_pending

            # (B) 청산 처리 — 청산 역할 배선 시 청산 노드(positions 주입 + 체결),
            # 미배선 시 기존 스칼라 decide_exit (ADR 0008 슬라이스 3).
            # "같은 봉 진입·청산 금지" — 일봉의 당일 청산 금지와 동치(가드 동형).
            if sub_runner.has_role("청산"):
                positions, liq_trades = self._apply_liquidation_role(
                    bar, sub_runner, positions, ds, bday_index, params, book
                )
                trades.extend(liq_trades)
                _realize(liq_trades)
            else:
                survivors: list[_Position] = []
                for pos in positions:
                    if bar <= pos.entry_bar:
                        survivors.append(pos)
                        continue
                    trade = self._check_exit(
                        pos, bar, ds, params, bday_index, bar_index, book
                    )
                    if trade is None:
                        survivors.append(pos)
                    else:
                        trades.append(trade)
                        _realize([trade])
                        report_partial_trades([_trade_to_partial(trade, "청산")])
                positions = survivors

            # 계좌 차단기 (엔진, 종가 MTM 최후체크) — 장중 first-trigger 청산
            # 통과분을 종가에 계좌 단위로 평가 (ADR 0008 슬라이스 4). book 활성
            # 시만. 계좌 평가는 종가에만 정합하므로 세션 마지막 봉 전용(불변).
            if (
                is_session_last
                and book is not None
                and params.account_stop_pct is not None
            ):
                positions, breaker_trades = self._apply_account_breaker(
                    bar, positions, ds, bday_index, params, book
                )
                trades.extend(breaker_trades)
                _realize(breaker_trades)

            # 세션 마감 강제청산 (ADR 0014 S5) — intraday·overnight=False면
            # 하룻밤을 넘기지 않는다. 실제 마지막 봉 종가 체결이라 정직하고,
            # exit_reason=end_of_session으로 창 끝(end_of_data)과 구분 계측된다.
            if (
                is_session_last
                and self._timeframe != "D"
                and not self._overnight
                and positions
            ):
                positions, eos_trades = self._close_end_of_session(
                    bar, positions, ds, bday_index, params, book
                )
                trades.extend(eos_trades)
                _realize(eos_trades)

            if is_session_last:
                # 일별 MTM — 자본금 레이어면 현금계좌 평가, 아니면 슬롯 평가.
                # 곡선 진실원본은 봉 단위가 아니라 **일별**(ADR 0011 불변).
                if book is not None:
                    book.record_day(d, positions, self._prices)
                else:
                    assert slot_book is not None
                    slot_book.record_day(d, positions, self._prices)
                exposure_samples.append(len(positions) / params.max_positions)

            # (C)(D) 발굴·퇴출 역할 = 세션 마지막 봉 (EOD 확정 일봉 판정 의미 —
            # 역할별 이중 시간축, 설계문서 §2-3).
            self._discover_ref_ts = self._ref_ts(bar) if is_session_last else None
            self._exit_ref_ts = self._discover_ref_ts
            evicted_today: set[str] = set()
            if is_session_last and sub_runner.has_role("퇴출"):
                evicted_today = self._apply_exit_role(d, sub_runner, watchlist)
            exclude_today: frozenset[str] | set[str] = (
                evicted_today if params.block_readd_same_day else frozenset()
            )

            if is_session_last and d in visit_set:
                self._discover_to_watchlist(
                    d, sub_runner, watchlist, exclude_today
                )

            # (E) 타점 → pending 진입 예약 — 매 봉 (intraday의 핵심 스텝. 타점
            # 역할 미배선 시 watchlist 전부 빈통과; 슬롯 부족분은 잔류 재평가)
            self._apply_timing(
                bar,
                sub_runner,
                watchlist,
                positions,
                pending,
                bars,
                bar_index,
                params,
                exclude_today,
            )
            if is_session_last:
                # 하루 처리(발굴·퇴출·타점) 후 잔류 watchlist 크기 — 후보 적체 진단
                self._funnel["watchlist_sizes"].append(len(watchlist))

        # 잔여 포지션 — 마지막 영업일 종가로 강제 청산
        if positions:
            last_day = business_days[-1]
            for pos in positions:
                trade = self._force_exit_end_of_data(
                    pos, last_day, ds, bday_index, params, book
                )
                if trade is not None:
                    trades.append(trade)
                    report_partial_trades([_trade_to_partial(trade, "청산")])

        # 곡선 진실원본 — 자본 레이어가 켜져 있으면 현금계좌 MTM, 아니면 슬롯.
        # 어느 쪽이든 같은 키·스키마라 소비자가 분기하지 않는다.
        equity_curve = book.curve if book is not None else slot_book.curve  # type: ignore[union-attr]
        equity_basis = "capital" if book is not None else "slot"
        _attach_benchmark(equity_curve, ds, params.benchmark_ticker)

        assumptions = _build_assumptions(params)
        intraday_diag: dict[str, Any] | None = None
        if self._timeframe != "D":
            # intraday 계측 (ADR 0014 S5) — 제품 목표의 직접 계기판. D 런은
            # 이 블록을 안 타 결과 스키마가 바이트 불변(골든 보존).
            assumptions["timeframe"] = self._timeframe
            held = [t["hold_bars"] for t in trades if "hold_bars" in t]
            intraday_diag = {
                "trades_per_day": (
                    len(trades) / len(business_days) if business_days else 0.0
                ),
                "avg_hold_bars": (
                    sum(held) / len(held) if held else None
                ),
                "session_close_exits": sum(
                    1 for t in trades if t["exit_reason"] == "end_of_session"
                ),
            }
        return _build_trades_df(
            trades, params.max_positions, book, self._funnel,
            daily_counts=self._daily_counts_log,
            equity_curve=equity_curve,
            equity_basis=equity_basis,
            exposure_samples=exposure_samples,
            assumptions=assumptions,
            intraday_diag=intraday_diag,
        )

    # ------------------------------------------------------------------
    # 단계별 헬퍼
    # ------------------------------------------------------------------

    def _apply_exit_role(
        self,
        d: date,
        sub_runner,
        watchlist: list[dict[str, Any]],
    ) -> set[str]:
        """퇴출 역할 sub-pipeline 통과 종목(추세 이탈)을 watchlist에서 제거.

        현재 watchlist를 주입해 실행하고 통과한(=퇴출 대상) ticker를 뺀다. 같은
        추세이탈 노드가 보유분엔 청산으로 적용되나(설계문서 §3.6), 이번 슬라이스는
        청산 역할 미배선(기존 스칼라 유지).

        반환: 이번 호출에서 *실제로 watchlist에서 제거된* ticker 집합
        (= 퇴출 통과 ∩ 제거 전 watchlist). 20-A evicted_today 산정용(조건 1).
        """
        if not watchlist:
            return set()
        before = {w["ticker"] for w in watchlist}
        result = sub_runner.run_role_at(
            "퇴출", d,
            **self._with_ref_ts({"watchlist": tuple(watchlist)}, self._exit_ref_ts),
        )
        rows = (
            result.node_results.get(result.terminal_node_ids[0], [])
            if result.terminal_node_ids
            else []
        )
        removed = {r["ticker"] for r in rows} & before  # 실제 제거분만
        if removed:
            watchlist[:] = [
                w for w in watchlist if w["ticker"] not in removed
            ]
        return removed

    def _apply_liquidation_role(
        self,
        bar: BarKey,
        sub_runner,
        positions: list[_Position],
        ds,
        bday_index: dict[date, int],
        params: BacktestParams,
        book: _CapitalBook | None,
    ) -> tuple[list[_Position], list[dict[str, Any]]]:
        """청산 역할 sub-pipeline에 현재 positions를 주입해 청산 대상을 결정하고
        (exit_reason/exit_price), 엔진이 체결·자본 반영(_finalize_trade)한다. 진입
        봉 이후만 청산 대상(같은 봉 진입은 보유 — 일봉의 당일 보유와 동치). 노드가
        stop/take 체결가를 내므로 엔진은 자본 반영만 — ADR 0008 경계(결정=노드,
        자본=엔진).

        슬리피지도 이 경계를 따른다: 노드가 낸 값은 "얼마에 팔기로 했나"(결정)
        이고, 거기서 얼마나 나쁘게 체결되는지는 엔진 몫이라 ``_sell_fill_price``를
        여기서 얹는다. 노드가 s를 알 필요가 없다.
        """
        d = bar.day
        eligible = [p for p in positions if bar > p.entry_bar]
        survivors = [p for p in positions if bar <= p.entry_bar]
        if not eligible:
            return positions, []
        injected = tuple(
            {
                "ticker": p.ticker,
                "name": p.name,
                "avg_price": p.entry_price,
                "days_held": bday_index[d] - bday_index[p.entry_date],
            }
            for p in eligible
        )
        result = sub_runner.run_role_at(
            "청산", d,
            **self._with_ref_ts({"positions": injected}, self._ref_ts(bar)),
        )
        rows = (
            result.node_results.get(result.terminal_node_ids[0], [])
            if result.terminal_node_ids
            else []
        )
        # S6 라이브 발견: 실모델이 청산 포트에 positions_source를 직결해
        # exit_price 없는 행이 넘어왔고 원시 KeyError('exit_price')가 났다 —
        # 에러 텍스트가 self-heal 입력이 되도록 계약 위반을 여기서 정확히 말한다.
        bad = [
            r for r in rows if "exit_price" not in r or "exit_reason" not in r
        ]
        if bad:
            raise ValueError(
                "청산 역할 sub-pipeline의 종착 결과에 exit_price·exit_reason이 "
                "없습니다 — 청산 포트의 종착 노드는 liquidation_signal처럼 "
                "청산 대상과 체결 정보를 산출해야 합니다. positions_source를 "
                "청산 포트에 직접 연결하지 마세요. 손절/익절만 쓸 거면 청산 "
                "포트를 비우고 Trade 노드의 stop_loss_pct·take_profit_pct "
                "파라미터를 쓰면 됩니다."
            )
        exit_map = {r["ticker"]: r for r in rows}
        trades: list[dict[str, Any]] = []
        for p in eligible:
            ex = exit_map.get(p.ticker)
            if ex is None:
                survivors.append(p)
                continue
            exit_price = _sell_fill_price(
                float(ex["exit_price"]), params.slippage_pct
            )
            trade = _finalize_trade(
                _trade_dict(
                    p, d, exit_price, ex["exit_reason"], bday_index,
                    params.commission_pct, params.tax_pct,
                    hold_bars=self._maybe_hold_bars(bar, p),
                ),
                p, exit_price, book,
            )
            trades.append(trade)
            report_partial_trades([_trade_to_partial(trade, "청산")])
        return survivors, trades

    def _discover_to_watchlist(
        self,
        visit_t: date,
        sub_runner,
        watchlist: list[dict[str, Any]],
        exclude: frozenset[str] | set[str] = frozenset(),
    ) -> None:
        """발굴 역할 sub-pipeline을 시점 ``visit_t``로 실행해 통과 종목을
        watchlist에 등록한다. 이미 있으면 register_date를 유지(갈래B 이월).
        ``exclude``: 당일 퇴출돼 같은 날 재등록 금지할 ticker(20-A).
        """
        result = sub_runner.run_role_at(
            "발굴", visit_t, **self._with_ref_ts({}, self._discover_ref_ts)
        )
        # 라이브 깔때기 — 그 영업일 sub-pipeline 노드별 통과 행 수
        # (이력·모니터 통합 모달 "노드 카운트" 탭). 이벤트(라이브)와 결과
        # 컬럼(재열람) 양쪽에 같은 payload를 싣는다.
        items = [
            {"node_id": nid, "count": len(rows)}
            for nid, rows in result.node_results.items()
        ]
        report_daily_node_counts(visit_t.isoformat(), items)
        self._daily_counts_log.append(
            {"date": visit_t.isoformat(), "items": items}
        )
        if not result.terminal_node_ids:
            return
        rows = result.node_results.get(result.terminal_node_ids[0], [])
        self._funnel["discover_passes_total"] += len(rows)
        existing = {w["ticker"] for w in watchlist}
        for row in rows:
            ticker = row.get("ticker")
            if ticker is None or ticker in existing or ticker in exclude:
                continue  # 재발굴 / 당일 퇴출(20-A) — 등록 안 함
            entry = {
                "ticker": ticker,
                "name": row.get("name"),
                "register_date": visit_t,
            }
            entry.update(
                {
                    k: v
                    for k, v in row.items()
                    if k.startswith(("score_", "weight_"))
                }
            )
            watchlist.append(entry)
            existing.add(ticker)

    def _apply_timing(
        self,
        bar: BarKey,
        sub_runner,
        watchlist: list[dict[str, Any]],
        positions: list[_Position],
        pending: list[_PendingEntry],
        bars: list[BarKey],
        bar_index: dict[BarKey, int],
        params: BacktestParams,
        exclude: frozenset[str] | set[str] = frozenset(),
    ) -> None:
        """watchlist 중 타점 도달 종목을 **다음 봉** 진입으로 예약(pending).

        차봉 진입 = 신호 봉 체결 금지 — 일봉의 "다음 영업일 진입"과 동치(S3b
        일반화). 타점 역할 미배선 시 watchlist 전부가 타점 통과(빈통과). 슬롯
        (max_positions − 보유 − 대기)만큼만 select_entries로 고르고, 선택분은
        watchlist에서 제거(pending 이동), 나머지는 잔류해 다음 시점 재평가한다.
        """
        d = bar.day
        if not watchlist:
            return
        slots = params.max_positions - len(positions) - len(pending)
        if slots <= 0:
            # watchlist에 후보가 있는데 슬롯이 없어 진입 못 한 날 — 진입량 병목
            self._funnel["slot_blocked_days"] += 1
            return
        if sub_runner.has_role("타점"):
            # 타점 역할 sub-pipeline — 현재 watchlist 주입(WatchlistSource가 방출)
            result = sub_runner.run_role_at(
                "타점", d,
                **self._with_ref_ts(
                    {"watchlist": tuple(watchlist)}, self._ref_ts(bar)
                ),
            )
            candidates = (
                result.node_results.get(result.terminal_node_ids[0], [])
                if result.terminal_node_ids
                else []
            )
        else:
            candidates = list(watchlist)  # 빈통과 — watchlist 전부 타점 통과
        self._funnel["timing_passes_total"] += len(candidates)
        held_or_queued = (
            {p.ticker for p in positions}
            | {e.ticker for e in pending}
            | set(exclude)  # 20-A: 당일 퇴출 종목 같은 날 매수 금지(이중 안전)
        )
        # 선택 결정은 공유 규칙 엔진 (ADR 0005). 다음 영업일·진입은 어댑터.
        selected = list(
            select_entries(
                rows=candidates,
                sort_by_column=params.sort_by_column,
                slots=slots,
                exclude_tickers=held_or_queued,
            )
        )
        if not selected:
            return
        idx = bar_index.get(bar)
        if idx is None or idx + 1 >= len(bars):
            return  # 다음 봉 없음(창 마지막 봉) — 진입 불가
        entry_bar = bars[idx + 1]
        selected_tickers: set[str] = set()
        for cand in selected:
            pending.append(
                _PendingEntry(
                    ticker=cand["ticker"],
                    entry_bar=entry_bar,
                    score_cols=_extract_score_cols(cand),
                )
            )
            selected_tickers.add(cand["ticker"])
        # pending으로 옮긴 종목은 watchlist에서 제거(나머지 잔류)
        watchlist[:] = [
            w for w in watchlist if w["ticker"] not in selected_tickers
        ]

    def _open_position(
        self,
        entry: _PendingEntry,
        bar_key: BarKey,
        ds,
        params: BacktestParams,
        book: _CapitalBook | None,
        open_positions: list[_Position],
    ) -> _Position | None:
        d = bar_key.day
        ohlcv = self._bar_ohlcv(ds, entry.ticker, bar_key, self._timeframe)
        if len(ohlcv) == 0:
            # 진입일 일봉 결손(과거 데이터 미보유·상장 전·거래정지 등) —
            # 조용한 None 금지. 자본부족 skip과 동형의 진단 행을 라이브
            # 모니터링 buffer에 emit해 사용자가 "왜 진입 0인지" 거래 탭에서
            # 즉시 추적 가능하게 한다.
            report_partial_trades(
                [
                    {
                        "action": "진입_skip",
                        "ticker": entry.ticker,
                        "name": _lookup_name(ds, entry.ticker),
                        "date": d.isoformat(),
                        "price": 0.0,
                        "qty": 0,
                        "reason": "ohlcv_missing",
                    }
                ]
            )
            return None
        row = ohlcv.iloc[0]
        bar = Bar(
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
        )
        # 진입 체결 결정도 공유 규칙 엔진 (ADR 0005). 어댑터가 체결가 해석.
        intent = decide_entry(
            entry_rule=params.entry_rule,
            bar=bar,
            entry_limit_pct=params.entry_limit_pct,
        )
        if intent is None:
            return None  # 미체결
        entry_price = _resolve_sim_entry_price(
            intent, bar, params.entry_limit_pct, params.slippage_pct
        )

        name = _lookup_name(ds, entry.ticker)
        pos = _Position(
            ticker=entry.ticker,
            name=name,
            entry_date=d,
            entry_price=entry_price,
            entry_bar=bar_key,
            score_cols=entry.score_cols,
        )
        if book is not None:
            shares, invested = book.size_and_buy(
                entry_price, open_positions, self._prices, d, params.max_positions,
                size_multiplier=_weight_multiplier(entry.score_cols),
            )
            if shares < 1:
                # 현금 부족 — 라이브 모니터링에 skip 행 표시(은폐 0)
                report_partial_trades(
                    [
                        {
                            "action": "진입_skip",
                            "ticker": entry.ticker,
                            "name": name,
                            "date": d.isoformat(),
                            "price": float(entry_price),
                            "qty": 0,
                            "reason": "insufficient_cash",
                        }
                    ]
                )
                return None
            pos.shares = shares
            pos.invested = invested
        # 진입 행을 라이브 모니터링 buffer에 추가 — 청산 페어가 만들어지기
        # 전에도 사용자가 진입을 즉시 봄(ADR 0005 §sizing 라이브 피드).
        report_partial_trades(
            [
                {
                    "action": "진입",
                    "ticker": entry.ticker,
                    "name": name,
                    "date": d.isoformat(),
                    "price": float(entry_price),
                    "qty": int(pos.shares) if pos.shares else 0,
                    "reason": "",
                }
            ]
        )
        return pos

    @staticmethod
    def _with_ref_ts(kw: dict, ref_ts) -> dict:
        """reference_ts가 있을 때만 kwarg로 싣는다 — D 실행은 예전 호출 형태
        그대로라 reference_ts를 모르는 기존 sub_runner fake·구현이 안 깨진다."""
        if ref_ts is not None:
            kw["reference_ts"] = ref_ts
        return kw

    def _ref_ts(self, bar: BarKey):
        """이번 봉의 기준 봉 종료 시각 — intraday일 때만 (D=None, 기존 그대로).

        역할 sub-pipeline(run_role_at)과 노드 load_bars가 이 시각으로 "어디까지
        완결 봉인가"를 판정한다 (ADR 0014 S5).
        """
        if self._timeframe == "D":
            return None
        from .bars import bar_ts

        return bar_ts(bar, self._timeframe)

    def _maybe_hold_bars(self, exit_bar: BarKey, pos: _Position) -> int | None:
        """intraday 런의 보유 봉 수 (D=None — 거래 스키마 불변, 골든 보존)."""
        if self._timeframe == "D":
            return None
        return self._bar_index[exit_bar] - self._bar_index[pos.entry_bar]

    @staticmethod
    def _bar_ohlcv(ds, ticker: str, bar: BarKey, timeframe: str) -> pd.DataFrame:
        """이번 봉의 OHLCV 1행 — 진입 체결·청산 판정의 데이터 seam.

        일봉은 그날 일봉, intraday는 그 봉의 분봉(ts=bar_close)이다. 없으면 빈
        DataFrame(결측 봉 무합성 — ADR 0014). 컬럼은 open/high/low/close 공통.
        """
        if timeframe == "D":
            return ds.get_ohlcv([ticker], bar.day, bar.day)
        from .bars import bar_ts

        ts = bar_ts(bar, timeframe)
        return ds.get_intraday_ohlcv([ticker], ts, ts, timeframe)

    def _check_exit(
        self,
        pos: _Position,
        bar_key: BarKey,
        ds,
        params: BacktestParams,
        bday_index: dict[date, int],
        bar_index: dict[BarKey, int],
        book: _CapitalBook | None,
    ) -> dict[str, Any] | None:
        d = bar_key.day
        ohlcv = self._bar_ohlcv(ds, pos.ticker, bar_key, self._timeframe)
        if len(ohlcv) == 0:
            return None  # 데이터 없음 (거래정지·결측 봉 등) — 다음 봉 재시도
        row = ohlcv.iloc[0]
        bar = Bar(
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
        )
        # 결정은 공유 규칙 엔진 (ADR 0005). 백테스트 어댑터는 의도의
        # price_policy를 그 바에 해석해 체결가를 만든다 — 갭-체결
        # 의미론(ADR 0001)은 _resolve_sim_exit_price에 보존(비트-동일).
        # 시간 청산 입력 = 보유 **봉** 수 (S3b) — 일봉에선 영업일 수와 동치라
        # hold_days 의미 불변. intraday의 hold_bars도 같은 자로 잰다.
        bars_held = bar_index[bar_key] - bar_index[pos.entry_bar]
        intent = decide_exit(
            entry_price=pos.entry_price,
            bar=bar,
            days_held=bars_held,
            stop_loss_pct=params.stop_loss_pct,
            take_profit_pct=params.take_profit_pct,
            hold_days=(
                params.hold_days if self._timeframe == "D" else self._hold_bars
            ),
        )
        if intent is None:
            return None
        exit_price = _resolve_sim_exit_price(
            intent,
            bar,
            pos.entry_price,
            params.stop_loss_pct,
            params.take_profit_pct,
            params.slippage_pct,
        )
        return _finalize_trade(
            _trade_dict(
                pos,
                d,
                exit_price,
                intent.reason,
                bday_index,
                params.commission_pct,
                params.tax_pct,
                hold_bars=self._maybe_hold_bars(bar_key, pos),
            ),
            pos,
            exit_price,
            book,
        )

    def _force_exit_end_of_data(
        self,
        pos: _Position,
        last_day: date,
        ds,
        bday_index: dict[date, int],
        params: BacktestParams,
        book: _CapitalBook | None,
    ) -> dict[str, Any] | None:
        ohlcv = ds.get_ohlcv([pos.ticker], pos.entry_date, last_day)
        if len(ohlcv) == 0:
            # 진입했는데 마감 데이터도 없음 — 진입가로 청산(손익 0) 처리하지 않고 skip
            return None
        ohlcv = ohlcv.sort_values("date")
        last_row = ohlcv.iloc[-1]
        exit_date = pd.Timestamp(last_row["date"]).date()
        # 강제청산도 실제 매도라 슬리피지를 면제하지 않는다 — 청산 경로 넷 중
        # 하나라도 새면 가정 고지 배너가 낙관 쪽으로 거짓말한다.
        exit_price = _sell_fill_price(
            float(last_row["close"]), params.slippage_pct
        )
        eod_bar = BarKey(exit_date, self._bars_per_day - 1)
        return _finalize_trade(
            _trade_dict(
                pos,
                exit_date,
                exit_price,
                "end_of_data",
                bday_index,
                params.commission_pct,
                params.tax_pct,
                hold_bars=self._maybe_hold_bars(eod_bar, pos),
            ),
            pos,
            exit_price,
            book,
        )

    def _close_end_of_session(
        self,
        bar: BarKey,
        positions: list[_Position],
        ds,
        bday_index: dict[date, int],
        params: BacktestParams,
        book: _CapitalBook | None,
    ) -> tuple[list[_Position], list[dict[str, Any]]]:
        """세션 마지막 봉 종가로 잔여 보유 전량 청산 (intraday·overnight=False).

        같은 봉 진입분은 없다 — (A)가 세션 마지막 봉 진입을 skip한다. 마지막
        봉 데이터 결손(거래정지 등) 종목은 청산 불가로 잔류(다음 세션 재시도)
        — 없는 봉에 체결가를 지어내지 않는다.
        """
        survivors: list[_Position] = []
        trades: list[dict[str, Any]] = []
        for pos in positions:
            ohlcv = self._bar_ohlcv(ds, pos.ticker, bar, self._timeframe)
            if len(ohlcv) == 0:
                survivors.append(pos)
                continue
            fill = _sell_fill_price(
                float(ohlcv.iloc[0]["close"]), params.slippage_pct
            )
            trade = _finalize_trade(
                _trade_dict(
                    pos, bar.day, fill, "end_of_session", bday_index,
                    params.commission_pct, params.tax_pct,
                    hold_bars=self._maybe_hold_bars(bar, pos),
                ),
                pos, fill, book,
            )
            trades.append(trade)
            report_partial_trades([_trade_to_partial(trade, "청산")])
        return survivors, trades

    def _apply_account_breaker(
        self,
        bar: BarKey,
        positions: list[_Position],
        ds,
        bday_index: dict[date, int],
        params: BacktestParams,
        book: _CapitalBook,
    ) -> tuple[list[_Position], list[dict[str, Any]]]:
        """종가 MTM 계좌 차단기 — 한 종목 평가손실 ≥ account_stop_pct×계좌 → 종가 청산.

        일봉에선 계좌 전체 평가가 종가에만 정합하므로(장중 equity는 비현실 근사),
        장중 first-trigger 청산을 통과한 보유분을 종가에 평가한다. 계좌 equity는
        차단 판정 전 전체(현 보유 종가 MTM)로 한 번 고정 — 한 종목 청산이 다른
        종목의 판정 기준을 흔들지 않는다. 진입 당일은 보유(d > entry_date).
        exit_reason=account_block, 종가 체결 (ADR 0008 슬라이스 4).

        슬리피지 해석: **판정은 시장 종가, 악화는 체결에만**. equity·손실 계산은
        원 종가(``_day_close``)로 하고 s는 ``_sell_fill_price``로 체결가에만
        붙인다 — 판정 입력에 s를 미리 먹이면 실제보다 이른 날 차단이 걸린다.
        (진입가에는 매수 슬리피지가 이미 들어 있고 이건 그대로 판정에 쓴다.
        그 진입이 정말 더 비쌌으므로 평가손실도 정말 더 크다 — s가 판정에
        닿는 경로는 취득원가뿐이고, 종가·계좌 평가 쪽으론 새지 않는다.)
        """
        d = bar.day
        eligible = [p for p in positions if bar > p.entry_bar]
        if not eligible:
            return positions, []
        equity = book._equity(positions, self._prices, d)
        if equity <= 0:
            return positions, []
        threshold = params.account_stop_pct * equity
        survivors = [p for p in positions if bar <= p.entry_bar]
        trades: list[dict[str, Any]] = []
        for p in eligible:
            close = self._prices.close(p.ticker, d)
            if close is None:
                survivors.append(p)
                continue
            loss = (p.entry_price - close) * p.shares  # 판정 = 원 종가
            if loss >= threshold:
                fill = _sell_fill_price(close, params.slippage_pct)
                trade = _finalize_trade(
                    _trade_dict(
                        p, d, fill, "account_block", bday_index,
                        params.commission_pct, params.tax_pct,
                        hold_bars=self._maybe_hold_bars(bar, p),
                    ),
                    p, fill, book,
                )
                trades.append(trade)
                report_partial_trades([_trade_to_partial(trade, "청산")])
            else:
                survivors.append(p)
        return survivors, trades


def run_backtest(
    params: BacktestParams,
    sub_runner,
    context: ExecutionContext,
) -> pd.DataFrame:
    """백테스트 sim 어댑터 진입점. ``mode=백테스트`` 노드가 호출.

    호출 노드가 ``context.data_source`` 존재를 보장한 뒤 위임한다.
    """
    return _BacktestEngine().run(params, sub_runner, context)


# ─────────────────────────────────────────────────────────────────────
# 자유 함수 — pure helpers
# ─────────────────────────────────────────────────────────────────────


def _extract_score_cols(row: dict[str, Any]) -> dict[str, Any]:
    # score_*(점수) + weight_*(비중 배율, ADR 0008 슬라이스 4)를 발굴→watchlist→
    # pending→진입까지 운반. weight_*는 _open_position이 사이징 배율로 읽는다.
    return {
        k: v for k, v in row.items() if k.startswith(("score_", "weight_"))
    }


def _weight_multiplier(score_cols: dict[str, Any]) -> float:
    """운반된 모든 ``weight_*`` 배율을 곱해 최종 사이징 배율 (ADR 0008 슬라이스 4·7).

    발굴 변동성 배율(``weight_size``)과 타점 시황 구간 배율(``weight_regime``)이
    함께 곱해진다 — 균등몫에 한 번에 적용. 각 항목이 부재/NaN/비양수면 그 항목만
    1.0(균등)으로 폴백 — 배율 노드 미배선이나 데이터 부족 종목이 안전하게
    환원된다(decide_qty는 유효 배율을 가정). 모든 weight_* 부재 시 1.0(균등,
    후방호환 비트 동일).
    """
    mult = 1.0
    for key, raw in score_cols.items():
        if not key.startswith("weight_"):
            continue
        try:
            wf = float(raw)
        except (TypeError, ValueError):
            continue  # 폴백: 이 항목 1.0
        if wf != wf or wf <= 0:  # NaN 또는 비양수 → 폴백 1.0
            continue
        mult *= wf
    return mult


def _lookup_name(ds, ticker: str) -> str | None:
    try:
        names = ds.get_ticker_names([ticker])
    except Exception:
        return None
    if len(names) == 0:
        return None
    return str(names.iloc[0]["name"])


def _net_return(
    entry_price: float, exit_price: float, commission_pct: float, tax_pct: float
) -> float:
    """주수 무관 순(net) 수익률.

    매수 1주 실비용 = entry·(1+commission), 매도 1주 실수령 = exit·(1−commission−tax).
    퍼센트 모델이 share-free를 유지하도록 1주 기준으로 정의한다.
    """
    buy = entry_price * (1.0 + commission_pct)
    sell = exit_price * (1.0 - commission_pct - tax_pct)
    return (sell - buy) / buy


def _sell_fill_price(price: float, slippage_pct: float) -> float:
    """매도 체결가에 슬리피지 적용 — 모든 청산 경로의 단일 정의.

    청산 경로는 넷이고(스칼라 규칙·청산 노드·계좌 차단기·데이터끝 강제청산)
    체결가 출처가 제각각이라, 여기를 안 거치는 경로가 하나만 있어도 가정 고지
    배너의 "왕복 = 수수료×2 + 세금 + 슬리피지×2"가 낙관 쪽으로 거짓말한다.
    복사본을 만들지 말고 전부 이 함수를 지나가게 한다.

    **판정과 체결의 분리**: s는 "얼마에 팔렸나"만 바꾼다. 청산 트리거(임계가
    터치·계좌 손실률)는 시장 데이터와 취득원가로 이미 결정돼 있고, 이 함수는
    그 뒤에 붙는다.
    """
    return price * (1.0 - slippage_pct)


def _resolve_sim_entry_price(
    intent: EntryFillIntent,
    bar: Bar,
    entry_limit_pct: float | None,
    slippage_pct: float = 0.0,
) -> float:
    """백테스트 sim 어댑터: 진입 의도의 price_policy를 그 바에 해석.

    open/close/limit 정책이 기존 ``_open_position``이 쓰던 체결가와
    비트-동일(``slippage_pct=0.0``).

    슬리피지는 *반환값*에만 매수 방향(×(1+s))으로 얹는다. 여기서 처리하면
    ``_net_return``(퍼센트 모델)과 ``_CapitalBook``(원화 모델) 양쪽이 같은
    체결가를 물려받아 자동 정합된다.

    **limit 정책의 도달 판정은 이 함수 밖(``decide_entry``)에서 슬리피지 적용
    *전* 가격으로 끝나 있다** — 지정가에 저가가 닿았는지는 시장 데이터의
    문제이고, 닿은 뒤 얼마나 나쁘게 체결되는지는 별개 문제다. 그래서 s를
    키워도 미체결이 체결로 바뀌거나 그 반대가 되지 않는다.
    """
    if intent.price_policy == "open":
        base = bar.open
    elif intent.price_policy == "close":
        base = bar.close
    else:  # "limit"
        base = bar.open * (1.0 + (entry_limit_pct or 0.0))
    return base * (1.0 + slippage_pct)


def _resolve_sim_exit_price(
    intent: ExitIntent,
    bar: Bar,
    entry_price: float,
    stop_loss_pct: float | None,
    take_profit_pct: float | None,
    slippage_pct: float = 0.0,
) -> float:
    """백테스트 sim 어댑터: 엔진 의도의 price_policy를 그 바에 해석.

    open/stop/take/close 정책이 기존 ``_check_exit``가 쓰던 체결가와
    비트-동일(``slippage_pct=0.0``) — 갭-체결 의미론(ADR 0001)은 여기
    보존된다. stop/take 정책은 엔진 불변식상 해당 pct가 not None일 때만
    emit된다.

    진입과 대칭으로 슬리피지는 *반환값*에만 매도 방향(``_sell_fill_price``)으로
    얹는다. 청산 트리거 판정(``decide_exit``)은 진입가에서 파생한 임계가와 그
    바를 비교해 이미 끝나 있어, s는 "언제 팔렸나"가 아니라 "얼마에 팔렸나"만
    바꾼다.
    """
    policy = intent.price_policy
    if policy == "open":
        base = bar.open
    elif policy == "close":
        base = bar.close
    elif policy == "stop" and stop_loss_pct is not None:
        base = entry_price * (1.0 - stop_loss_pct)
    elif policy == "take" and take_profit_pct is not None:
        base = entry_price * (1.0 + take_profit_pct)
    else:
        raise AssertionError(f"unreachable exit price policy: {policy}")
    return _sell_fill_price(base, slippage_pct)


def _trade_to_partial(trade: dict[str, Any], action: str) -> dict[str, Any]:
    """trade dict(_trade_dict 산출) → TradeMonitor 행. 백테스트 청산 시 사용.

    qty는 자본금 레이어 활성 시에만 산출(book) → 미활성이면 0.
    """
    exit_date = trade["exit_date"]
    return {
        "action": action,
        "ticker": trade["ticker"],
        "name": trade.get("name"),
        "date": exit_date.isoformat() if hasattr(exit_date, "isoformat") else str(exit_date),
        "price": float(trade["exit_price"]),
        "qty": int(trade.get("shares") or 0),
        "reason": str(trade.get("exit_reason", "")),
    }


def _finalize_trade(
    trade: dict[str, Any],
    pos: _Position,
    exit_price: float,
    book: _CapitalBook | None,
) -> dict[str, Any]:
    """자본금 레이어 활성 시 거래에 ₩ 필드(shares/invested/pnl) + 매도 현금 반영."""
    if book is None:
        return trade
    pnl = book.sell(pos, exit_price)
    trade["shares"] = pos.shares
    trade["invested"] = pos.invested
    trade["pnl"] = pnl
    return trade


def _trade_dict(
    pos: _Position,
    exit_date: date,
    exit_price: float,
    exit_reason: ExitReason,
    bday_index: dict[date, int],
    commission_pct: float,
    tax_pct: float,
    *,
    hold_bars: int | None = None,
) -> dict[str, Any]:
    days_held = bday_index[exit_date] - bday_index[pos.entry_date]
    return_pct = _net_return(
        pos.entry_price, exit_price, commission_pct, tax_pct
    )
    out = {
        "ticker": pos.ticker,
        "name": pos.name,
        "entry_date": pos.entry_date,
        "entry_price": pos.entry_price,
        "exit_date": exit_date,
        "exit_price": exit_price,
        "hold_days": days_held,
        "return_pct": return_pct,
        "exit_reason": exit_reason,
        **pos.score_cols,
    }
    # intraday 전용 (ADR 0014 S5) — D 런은 키 자체가 없다(스키마·골든 불변).
    if hold_bars is not None:
        out["hold_bars"] = hold_bars
    return out


def _build_assumptions(params: BacktestParams) -> dict[str, Any]:
    """이 런이 깔고 있는 비용·체결 가정 (.scratch/product-benchmark/issues/03 B).

    UI 가정 고지 배너가 읽는 값의 단일 출처 — 배너가 숫자를 하드코딩하면
    파라미터를 바꾼 런에서 곧바로 거짓말이 된다. 파생값(왕복 비용 합)은 여기서
    만들지 않고 원재료만 싣는다: 합산 규칙(수수료 ×2 · 세금 ×1 · 슬리피지 ×2)은
    소비자가 함께 보여줘야 하는 *설명*이라 소비자 쪽 순수 함수로 둔다.
    """
    return {
        "commission_pct": params.commission_pct,
        "tax_pct": params.tax_pct,
        "slippage_pct": params.slippage_pct,
        "entry_rule": params.entry_rule,
        "entry_limit_pct": params.entry_limit_pct,
        "take_profit_pct": params.take_profit_pct,
    }


def _empty_trades_df() -> pd.DataFrame:
    return pd.DataFrame(columns=_TRADE_BASE_COLUMNS)


def _build_trades_df(
    trades: list[dict[str, Any]],
    max_positions: int,
    book: _CapitalBook | None = None,
    funnel: dict[str, Any] | None = None,
    daily_counts: list[dict[str, Any]] | None = None,
    equity_curve: list[dict[str, Any]] | None = None,
    equity_basis: str = "slot",
    exposure_samples: list[float] | None = None,
    assumptions: dict[str, Any] | None = None,
    intraday_diag: dict[str, Any] | None = None,
) -> pd.DataFrame:
    if not trades:
        return _empty_trades_df()
    df = pd.DataFrame(trades)
    base = [c for c in _TRADE_BASE_COLUMNS if c in df.columns]
    extra = [c for c in df.columns if c not in _TRADE_BASE_COLUMNS]
    df = df[base + extra]

    equity_curve = equity_curve if equity_curve is not None else []
    metrics = _compute_metrics(
        trades,
        max_positions,
        equity_curve,
        equity_basis=equity_basis,
        exposure_samples=exposure_samples or [],
    )

    if book is not None:
        final_capital = book.cash
        capital_mdd = min(
            (p["drawdown"] for p in book.curve), default=0.0
        )
        metrics = {
            **metrics,
            "initial_capital": book.initial,
            "final_capital": final_capital,
            "total_pnl": final_capital - book.initial,
            "capital_return": (
                final_capital / book.initial - 1.0 if book.initial > 0 else 0.0
            ),
            "capital_max_drawdown": capital_mdd,
        }
        df["capital_curve"] = [list(book.curve) for _ in range(len(df))]

    if assumptions is not None:
        # 성과 숫자가 아니라 "그 숫자가 서 있는 가정" — metrics에 얹어 결과·이력
        # 어디서 열어도 숫자와 가정이 같이 따라오게 한다.
        metrics = {**metrics, "assumptions": dict(assumptions)}

    df["metrics"] = [dict(metrics) for _ in range(len(df))]
    df["equity_curve"] = [list(equity_curve) for _ in range(len(df))]

    diagnostics = _compute_diagnostics(trades)
    if funnel is not None:
        diagnostics["funnel"] = _summarize_funnel(funnel, entry_count=len(trades))
    if intraday_diag is not None:
        diagnostics["intraday"] = dict(intraday_diag)
    df["diagnostics"] = [dict(diagnostics) for _ in range(len(df))]
    if daily_counts is not None:
        df["daily_node_counts"] = [list(daily_counts) for _ in range(len(df))]
    return df


def _compute_realized_curve(
    trades: list[dict[str, Any]], max_positions: int
) -> list[dict[str, Any]]:
    """[레거시] 청산일 오름차순 *산술합* 누적 수익률 + 실현 기준 drawdown.

    복리도 시간축도 아니라 headline 지표에서 물러났지만, 과거 런 30여 개와의
    연속성을 위해 ``slot_return_approx``·``realized_max_drawdown``의 산출원으로
    남는다 (.scratch/product-benchmark/issues/01 C). 노출되는 곡선은 일별
    MTM(``_SlotBook``/``_CapitalBook``)이다.
    """
    if not trades:
        return []
    sorted_t = sorted(trades, key=lambda t: t["exit_date"])
    curve: list[dict[str, Any]] = []
    cum = 0.0
    peak = 0.0
    i = 0
    n = len(sorted_t)
    # 같은 청산일 거래가 여러 개면 그 날짜에 포인트 1개만 — 날짜당 누적값이
    # equity curve의 옳은 의미이고, 시계열 소비자(lightweight-charts 등)는
    # time 오름차순·유니크를 강제하므로 중복 date를 내면 안 된다.
    while i < n:
        exit_date = sorted_t[i]["exit_date"]
        while i < n and sorted_t[i]["exit_date"] == exit_date:
            cum += float(sorted_t[i]["return_pct"]) / max_positions
            peak = max(peak, cum)
            i += 1
        v = 1.0 + cum
        v_peak = 1.0 + peak
        drawdown = (v - v_peak) / v_peak if v_peak > 0 else 0.0
        date_str = (
            exit_date.isoformat()
            if hasattr(exit_date, "isoformat")
            else str(exit_date)
        )
        curve.append(
            {
                "date": date_str,
                "cumulative_return": cum,
                "drawdown": drawdown,
            }
        )
    return curve


def _daily_returns(equities: list[float]) -> list[float]:
    """자산 시퀀스 → 일별 수익률 ``r_t = e_t/e_{t-1} − 1``.

    직전 값이 0 이하면(자산 소진) 비율이 정의되지 않아 그 구간을 건너뛴다 —
    표본이 잘리므로 호출부는 ``equity_depleted`` 플래그로 그 사실을 표면화한다.
    """
    out: list[float] = []
    for prev, cur in zip(equities, equities[1:]):
        if prev <= 0:
            continue
        out.append(cur / prev - 1.0)
    return out


def _downside_deviation(rets: list[float]) -> float:
    """하방편차 ``sqrt(Σ min(r − MAR, 0)² / N)``, MAR=0 (소르티노 관례 정의).

    '손실들끼리의 산포'(pstdev(음수 표본))가 아니다 — 그 자로 재면 하락일이
    1일이거나 매일 균일하게 빠지는 최악 곡선에서 0이 되어 *하방 없음*과
    구별되지 않는다. 분모 N은 하락일이 아니라 전체 표본 수.
    """
    if not rets:
        return 0.0
    return math.sqrt(sum(min(r, 0.0) ** 2 for r in rets) / len(rets))


def _compute_curve_metrics(curve: list[dict[str, Any]]) -> dict[str, Any]:
    """일별 자산곡선 → 시간축 성과 지표 (연 252영업일, 무위험수익률 0 가정).

    산포는 모집단 표준편차(``pstdev``) — 표본을 추정하는 게 아니라 그 기간
    자체를 기술하는 값이고, 옛 ``sharpe_ratio``와 같은 자를 쓴다.
    정의할 수 없는 값은 0/∞로 꾸미지 않고 ``None``으로 비운다 — 특히 자산이
    0 이하로 소진된 런의 CAGR은 0.0(성장 없음)이 아니라 **미정의**다.
    """
    if not curve:
        return {}
    equities = [float(p["equity"]) for p in curve]
    first, last = equities[0], equities[-1]
    total_return = last / first - 1.0 if first > 0 else 0.0
    mdd = min((float(p["drawdown"]) for p in curve), default=0.0)
    # 슬롯 산술 누적은 손실이 쌓이면 0 이하로 내려갈 수 있다 — 그 구간의
    # 비율 지표(성장률·일별 수익률)는 전부 의미를 잃는다.
    depleted = any(e <= 0 for e in equities)

    n_days = len(equities)
    growth = last / first if first > 0 else 0.0
    cagr = (
        growth ** (_TRADING_DAYS_PER_YEAR / n_days) - 1.0
        if growth > 0 and n_days > 0
        else None
    )

    rets = _daily_returns(equities)
    ann = math.sqrt(_TRADING_DAYS_PER_YEAR)
    if rets:
        mean_r = statistics.mean(rets)
        std_r = statistics.pstdev(rets)
        sharpe = mean_r / std_r * ann if std_r > 0 else 0.0
        down_dev = _downside_deviation(rets)
        sortino = mean_r / down_dev * ann if down_dev > 0 else None
    else:
        sharpe, sortino = 0.0, None

    return {
        "total_return": total_return,
        "max_drawdown": mdd,
        "cagr": cagr,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "calmar_ratio": (
            cagr / abs(mdd) if cagr is not None and mdd != 0 else None
        ),
        # True면 그 런의 비율 지표(CAGR·샤프·소르티노)는 표본이 잘렸거나
        # 정의되지 않는다 — UI가 그대로 고지한다.
        "equity_depleted": depleted,
    }


def _monthly_returns(
    curve: list[dict[str, Any]], value_key: str = "equity"
) -> dict[str, dict[str, float]]:
    """일별 자산곡선 → ``{"2024": {"01": 0.021, ..., "YTD": 0.153}}``.

    월 수익률 = 그 달 마지막 값 ÷ 직전 달 마지막 값 − 1 (첫 달의 기준선은
    곡선 시작값). ``YTD``는 월들의 *합*이 아니라 연말/연초 비율 — 복리다.

    **거래가 없는 달도 0.0으로 채운다** (.scratch/product-benchmark/issues/06 A):
    수익이 몇 달에 몰려 있는지 보는 게 이 표의 목적이라 12열이 어긋나면 안 된다.
    다만 그래서 "런이 걸치지 않은 달"과 "무변동인 달"이 같은 0.0으로 보인다 —
    표를 읽을 때 구간(start~end)을 같이 봐야 한다.

    ``value_key``로 ``benchmark_equity`` 계열도 같은 자로 잰다. 그 키가 하나라도
    빠진 곡선(지수 조회 실패)은 빈 dict — 반쪽 표를 만들지 않는다.
    """
    series: list[tuple[date, float]] = []
    for p in curve:
        if value_key not in p:
            return {}
        try:
            series.append((date.fromisoformat(str(p["date"])), float(p[value_key])))
        except (ValueError, TypeError):
            return {}
    if not series:
        return {}

    # 월말(그 달 마지막 포인트) 값만 시간순으로 — 곡선은 이미 날짜 오름차순.
    month_end: dict[tuple[int, int], float] = {}
    for d, v in series:
        month_end[(d.year, d.month)] = v

    def _ratio(cur: float, base: float) -> float:
        # 기준선이 0 이하(자산 소진)면 비율이 정의되지 않는다 — 0.0으로 두고
        # 표를 살린다. 그 런은 equity_depleted 플래그가 이미 서 있다.
        return cur / base - 1.0 if base > 0 else 0.0

    out: dict[str, dict[str, float]] = {}
    for year in sorted({y for y, _ in month_end}):
        out[str(year)] = {f"{m:02d}": 0.0 for m in range(1, 13)}

    prev = series[0][1]  # 첫 달의 기준선 = 곡선 시작값
    year_base = series[0][1]
    prev_year: int | None = None
    for year, month in sorted(month_end):
        if prev_year is not None and year != prev_year:
            year_base = prev  # 새 해의 기준선 = 전년 마지막 값
        value = month_end[(year, month)]
        out[str(year)][f"{month:02d}"] = _ratio(value, prev)
        out[str(year)]["YTD"] = _ratio(value, year_base)
        prev, prev_year = value, year
    return out


def _drawdown_events(
    curve: list[dict[str, Any]], top_n: int = 5
) -> list[dict[str, Any]]:
    """자산곡선 → 고점→저점→회복 구간, 깊이 내림차순 상위 ``top_n``개.

    MDD 숫자 하나는 "며칠 만에 회복했나"에 답하지 못한다 — 실제 감내
    가능성은 회복 기간이 결정한다 (.scratch/product-benchmark/issues/06 B).

    - ``duration_days`` = 고점→저점 영업일(하락에 걸린 기간)
    - ``recovery_days`` = 저점→고점 복귀 영업일. 곡선 끝까지 못 넘으면 None(미회복)
    두 값은 겹치지 않는다 — 합이 그 구간 전체 길이다.
    백엔드에 두는 이유: 런 이력에 함께 저장돼 나중에 런끼리 비교할 수 있어야 한다.
    """
    points: list[tuple[str, float]] = []
    for p in curve:
        try:
            points.append((str(p["date"]), float(p["equity"])))
        except (KeyError, ValueError, TypeError):
            return []
    if not points:
        return []

    events: list[dict[str, Any]] = []
    peak_i = 0
    trough_i: int | None = None

    def _close(recovery_i: int | None) -> None:
        assert trough_i is not None
        peak_v = points[peak_i][1]
        trough_v = points[trough_i][1]
        events.append(
            {
                "peak_date": points[peak_i][0],
                "trough_date": points[trough_i][0],
                "recovery_date": points[recovery_i][0] if recovery_i is not None else None,
                "depth": trough_v / peak_v - 1.0 if peak_v > 0 else 0.0,
                "duration_days": trough_i - peak_i,
                "recovery_days": recovery_i - trough_i if recovery_i is not None else None,
            }
        )

    for i in range(1, len(points)):
        value = points[i][1]
        if value >= points[peak_i][1]:
            if trough_i is not None:  # 고점 복귀 = 그 구간 종료
                _close(i)
                trough_i = None
            peak_i = i
        elif trough_i is None or value < points[trough_i][1]:
            trough_i = i
    if trough_i is not None:  # 곡선 끝까지 미회복
        _close(None)

    events = [e for e in events if e["depth"] < 0]
    events.sort(key=lambda e: e["depth"])  # 가장 깊은(가장 음수) 것이 먼저
    return events[:top_n]


def _profit_factor(trades: list[dict[str, Any]]) -> float | None:
    """Σ(이익 거래 순손익) ÷ |Σ(손실 거래 순손익)|. 손실 0건이면 None.

    순손익은 비용 반영 ``return_pct``로 잰다 — 자본 레이어 on/off와 무관하게
    같은 자를 써야 두 런을 비교할 수 있다(균등 비중 가정).
    """
    profit = sum(float(t["return_pct"]) for t in trades if float(t["return_pct"]) > 0)
    loss = sum(float(t["return_pct"]) for t in trades if float(t["return_pct"]) < 0)
    if loss == 0:
        return None
    return profit / abs(loss)


def _compute_metrics(
    trades: list[dict[str, Any]],
    max_positions: int,
    equity_curve: list[dict[str, Any]],
    equity_basis: str = "slot",
    exposure_samples: list[float] | None = None,
) -> dict[str, Any]:
    """headline 지표 = 일별 MTM 곡선 기반(정직) + 거래 집계 + 옛 값 개명 보존."""
    n = len(trades)
    if n == 0:
        return {}
    returns = [float(t["return_pct"]) for t in trades]
    wins = sum(1 for r in returns if r > 0)
    mean_r = statistics.mean(returns)
    avg_hold = sum(int(t["hold_days"]) for t in trades) / n
    samples = exposure_samples or []

    # 레거시 — 옛 headline(이벤트축 산술합·실현 기준·거래별 비율)을 개명 보존
    realized_curve = _compute_realized_curve(trades, max_positions)
    trade_std = statistics.pstdev(returns) if n > 1 else 0.0

    metrics: dict[str, Any] = {
        **_compute_curve_metrics(equity_curve),
        "win_rate": wins / n,
        "trade_count": n,
        "avg_return": mean_r,
        "avg_hold_days": avg_hold,
        "profit_factor": _profit_factor(trades),
        "exposure": statistics.mean(samples) if samples else 0.0,
        # 연×월 행렬·드로다운 구간 — 곡선에서만 나오는 파생물(이슈 06 A·B).
        # metrics에 실어 결과 패널과 런 이력이 같은 값을 본다.
        "monthly_returns": _monthly_returns(equity_curve),
        "drawdown_events": _drawdown_events(equity_curve),
        "equity_basis": equity_basis,
        "metrics_version": _METRICS_VERSION,
        "slot_return_approx": (
            realized_curve[-1]["cumulative_return"] if realized_curve else 0.0
        ),
        "realized_max_drawdown": min(
            (e["drawdown"] for e in realized_curve), default=0.0
        ),
        "trade_edge_ratio": mean_r / trade_std if trade_std > 0 else 0.0,
    }
    metrics.update(_benchmark_metrics(equity_curve, metrics.get("cagr")))
    return metrics


def _attach_benchmark(
    curve: list[dict[str, Any]], ds, benchmark_ticker: str | None
) -> None:
    """자산곡선 각 포인트에 ``benchmark_equity``(지수 buy&hold) 병기 — in-place.

    ``benchmark_ticker``가 None이면 전체 skip. 지수 조회는 기존 cutoff 경로
    (``DataSource.get_index_ohlcv``)를 그대로 타며, 곡선 기간 안에서만 조회한다
    (look-ahead 위협면 신설 0). 조회 실패·데이터 없음은 **경고 후 벤치마크 없이
    진행** — 발굴 결과를 계측 사정으로 버리지 않는다(텔레그램 노드 패턴과 일관).
    """
    if not benchmark_ticker or not curve:
        return
    start = date.fromisoformat(curve[0]["date"])
    end = date.fromisoformat(curve[-1]["date"])
    try:
        idx = ds.get_index_ohlcv(benchmark_ticker, start, end)
    except Exception:
        logger.warning(
            "벤치마크 지수 조회 실패 — 벤치마크 없이 진행 (index=%s)",
            benchmark_ticker,
            exc_info=True,
        )
        return
    if idx is None or len(idx) == 0:
        logger.warning(
            "벤치마크 지수 데이터 없음 — 벤치마크 없이 진행 (index=%s)",
            benchmark_ticker,
        )
        return

    idx = idx.sort_values("date")
    closes: list[tuple[date, float]] = [
        (pd.Timestamp(r["date"]).date(), float(r["close"]))
        for _, r in idx.iterrows()
    ]
    base_close = closes[0][1]
    if base_close <= 0:
        return
    base_equity = float(curve[0]["equity"])
    # 지수 휴장/결손일은 직전 종가로 이월(forward fill) — 곡선 포인트마다 값 1개.
    pos, last_close = 0, base_close
    for point in curve:
        d = date.fromisoformat(point["date"])
        while pos < len(closes) and closes[pos][0] <= d:
            last_close = closes[pos][1]
            pos += 1
        point["benchmark_equity"] = base_equity * (last_close / base_close)


def _benchmark_metrics(
    curve: list[dict[str, Any]], strategy_cagr: float | None
) -> dict[str, Any]:
    """벤치마크 병기 지표 — 없으면 빈 dict(키 자체를 만들지 않는다).

    ``beta``는 분산 0(지수 무변동)이면, ``alpha``는 beta가 없으면 None.
    """
    values = [
        float(p["benchmark_equity"]) for p in curve if "benchmark_equity" in p
    ]
    if len(values) != len(curve) or len(values) < 2:
        return {}
    bench_curve = _as_curve_points(values)
    bench = _compute_curve_metrics(bench_curve)
    out: dict[str, Any] = {
        "benchmark_return": bench["total_return"],
        "benchmark_cagr": bench["cagr"],
        "benchmark_max_drawdown": bench["max_drawdown"],
        # 월별 표의 회색 병기 행 — 전략과 같은 자(월말/직전 월말)로 잰다.
        "benchmark_monthly_returns": _monthly_returns(
            curve, value_key="benchmark_equity"
        ),
        # 어느 한쪽 CAGR이 미정의(자산 소진)면 초과분도 미정의
        "excess_cagr": (
            strategy_cagr - bench["cagr"]
            if strategy_cagr is not None and bench["cagr"] is not None
            else None
        ),
    }
    r_s = _daily_returns([float(p["equity"]) for p in curve])
    r_b = _daily_returns(values)
    beta: float | None = None
    if len(r_s) == len(r_b) and len(r_b) > 1:
        var_b = statistics.pvariance(r_b)
        if var_b > 0:
            mean_s, mean_b = statistics.mean(r_s), statistics.mean(r_b)
            cov = sum(
                (a - mean_s) * (b - mean_b) for a, b in zip(r_s, r_b)
            ) / len(r_b)
            beta = cov / var_b
    out["beta"] = beta
    out["alpha"] = (
        (statistics.mean(r_s) - beta * statistics.mean(r_b))
        * _TRADING_DAYS_PER_YEAR
        if beta is not None
        else None
    )
    return out


def _as_curve_points(values: list[float]) -> list[dict[str, Any]]:
    """자산 시퀀스 → 곡선 포인트(드로다운 포함). 벤치마크 지표 산출용."""
    points: list[dict[str, Any]] = []
    peak = values[0]
    for v in values:
        peak = max(peak, v)
        points.append(
            {
                "equity": v,
                "drawdown": (v - peak) / peak if peak > 0 else 0.0,
            }
        )
    return points


def _compute_diagnostics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """거래 레코드 집계 진단 — 성과(``_compute_metrics``)와 분리된 별도 계측.

    "본전/손실"의 원인을 진입품질(손익 분포)로 들여다본다. funnel(진입량)은
    엔진이 누적해 따로 합친다(거래 레코드엔 발굴/타점 통과량이 없음).
    """
    by_reason: dict[str, list[float]] = {}
    for t in trades:
        by_reason.setdefault(str(t["exit_reason"]), []).append(
            float(t["return_pct"])
        )
    exit_breakdown = {
        reason: {"count": len(rets), "avg_return": statistics.mean(rets)}
        for reason, rets in by_reason.items()
    }

    returns = [float(t["return_pct"]) for t in trades]
    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r < 0]
    avg_win = statistics.mean(wins) if wins else 0.0
    avg_loss = statistics.mean(losses) if losses else 0.0
    payoff = {
        "win_count": len(wins),
        "loss_count": len(losses),
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        # 손익비 = 평균 익절 ÷ |평균 손절|. 손절 0건이면 0.0(미정의 회피).
        "payoff_ratio": avg_win / abs(avg_loss) if avg_loss != 0 else 0.0,
    }

    by_quarter: dict[str, list[float]] = {}
    for t in trades:
        d = t["entry_date"]
        quarter = f"{d.year}Q{(d.month - 1) // 3 + 1}"
        by_quarter.setdefault(quarter, []).append(float(t["return_pct"]))
    quarter_breakdown = {
        q: {"trade_count": len(rets), "avg_return": statistics.mean(rets)}
        for q, rets in sorted(by_quarter.items())
    }

    return {
        "exit_breakdown": exit_breakdown,
        "payoff": payoff,
        "quarter_breakdown": quarter_breakdown,
    }


def _summarize_funnel(
    funnel: dict[str, Any], *, entry_count: int
) -> dict[str, Any]:
    """엔진이 누적한 raw funnel 카운터를 진단 요약으로 변환.

    discover/timing 통과는 시점 합(연인원), watchlist 크기는 일별 평균/최대,
    entry_count는 최종 체결 거래 수. "발굴→watchlist→타점→진입" 적체 위치를 본다.
    """
    sizes = funnel["watchlist_sizes"]
    return {
        "discover_passes_total": funnel["discover_passes_total"],
        "timing_passes_total": funnel["timing_passes_total"],
        "slot_blocked_days": funnel["slot_blocked_days"],
        "watchlist_avg_size": statistics.mean(sizes) if sizes else 0.0,
        "watchlist_max_size": max(sizes) if sizes else 0,
        "entry_count": entry_count,
    }
