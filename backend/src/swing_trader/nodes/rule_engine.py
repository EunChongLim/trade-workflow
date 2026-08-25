"""공유 규칙 엔진 — 진입/청산 *결정*(의도)을 내리는 순수 결정자.

ADR 0005(개정 2026-05-19): 세 실행 모드(백테스트/실테스트/실운영)가 같은
엔진을 호출하고 실행 어댑터만 다르다. 엔진은 결정(의도)만 emit하고
주문·체결·체결가는 산출하지 않는다 — 체결가는 어댑터 책임.

ADR 0001(2026-05-18): 갭-체결 우선순위. 시가가 임계가를 갭으로 관통하면
그 *시가*에 체결(임계가 아님). 갭 아니고 장중 터치면 임계가. 같은 바
장중 stop&take 동시 충족은 보수적으로 stop-우선.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

EntryRule = Literal["next_day_open", "next_day_close", "limit_price"]
ExitReason = Literal[
    "time",
    "stop_loss",
    "take_profit",
    "end_of_data",
    # intraday(ADR 0014 S5): overnight=False의 세션 마감 강제청산 — 실제 마지막
    # 봉 종가 체결이라 정직. 창 끝(end_of_data)과 구분해 계측된다.
    "end_of_session",
    "account_block",
    "ma_break",
    "volatility_exit",
    "disaster_stop",
]
# 어댑터가 의도를 체결가로 해석하는 정책 (엔진은 가격을 내지 않는다):
#  open=바 시가, stop=stop 임계가, take=take 임계가, close=바 종가,
#  limit=시가·entry_limit_pct로 산출한 지정가
ExitPricePolicy = Literal["open", "stop", "take", "close", "disaster_stop"]
EntryPricePolicy = Literal["open", "close", "limit"]


@dataclass(frozen=True)
class Bar:
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class ExitIntent:
    reason: ExitReason
    price_policy: ExitPricePolicy


@dataclass(frozen=True)
class EntryFillIntent:
    price_policy: EntryPricePolicy


def decide_entry(
    *,
    entry_rule: EntryRule,
    bar: Bar,
    entry_limit_pct: float | None,
) -> EntryFillIntent | None:
    """진입일 일봉 1개 기준 진입 *체결 결정*. 체결가는 내지 않는다.

    next_day_open/close는 무조건 체결(정책 open/close). limit_price는
    시가·entry_limit_pct로 산출한 지정가에 저가가 닿아야 체결(정책 limit),
    아니면 미체결(``None``).
    """
    if entry_rule == "next_day_open":
        return EntryFillIntent("open")
    if entry_rule == "next_day_close":
        return EntryFillIntent("close")
    # limit_price
    limit = bar.open * (1.0 + (entry_limit_pct or 0.0))
    if bar.low > limit:
        return None
    return EntryFillIntent("limit")


def decide_exit(
    *,
    entry_price: float,
    bar: Bar,
    days_held: int,
    stop_loss_pct: float | None,
    take_profit_pct: float | None,
    hold_days: int | None,
    ma_break_price: float | None = None,
    vol_ratio: float | None = None,
    vol_exit_ratio: float | None = None,
    disaster_stop_pct: float | None = None,
) -> ExitIntent | None:
    """일봉 1개 기준 청산 *결정*. 체결가는 내지 않는다(어댑터가 정책 해석).

    first-trigger 우선순위(ADR 0001·0008 슬라이스 5): 갭-down stop → 갭-up take →
    장중 stop → 장중 take → 20일선 이탈(종가) → 시간. 추세 트리거(``ma_break_price``)는
    종가 기준(추세 판정은 종가 확정 후). 트리거 없으면 ``None``.
    """
    disaster_price = (
        entry_price * (1.0 - disaster_stop_pct)
        if disaster_stop_pct is not None
        else None
    )
    stop_price = (
        entry_price * (1.0 - stop_loss_pct) if stop_loss_pct is not None else None
    )
    take_price = (
        entry_price * (1.0 + take_profit_pct)
        if take_profit_pct is not None
        else None
    )
    # 재앙 손절 최우선 (갭-down은 시가, 장중은 임계가) — ADR 0008 슬라이스 5
    if disaster_price is not None and bar.open <= disaster_price:
        return ExitIntent("disaster_stop", "open")
    if stop_price is not None and bar.open <= stop_price:
        return ExitIntent("stop_loss", "open")
    if take_price is not None and bar.open >= take_price:
        return ExitIntent("take_profit", "open")
    if disaster_price is not None and bar.low <= disaster_price:
        return ExitIntent("disaster_stop", "disaster_stop")
    if stop_price is not None and bar.low <= stop_price:
        return ExitIntent("stop_loss", "stop")
    if take_price is not None and bar.high >= take_price:
        return ExitIntent("take_profit", "take")
    if (
        vol_ratio is not None
        and vol_exit_ratio is not None
        and vol_ratio >= vol_exit_ratio
    ):
        return ExitIntent("volatility_exit", "close")
    if ma_break_price is not None and bar.close < ma_break_price:
        return ExitIntent("ma_break", "close")
    if hold_days is not None and days_held >= hold_days:
        return ExitIntent("time", "close")
    return None


def decide_qty(
    *,
    equity: float,
    cash: float,
    entry_price: float,
    max_positions: int,
    commission_pct: float,
    size_multiplier: float = 1.0,
) -> int:
    """진입 1건 사이징 — (자본/max_positions × 비중 배율) - 가용 현금 제약 - 단가
    /수수료 안전마진. ADR 0005(개정 2026-05-20): 백테스트·실테스트가 같은
    함수를 호출해 sim/live sizing 드리프트 0. 0주 반환은 어댑터가 진입
    skip(현금 부족 / 단가 너무 높음 / 잘못된 입력)으로 해석.

    ``size_multiplier``(ADR 0008 슬라이스 4): 균등몫에 곱하는 변동성 반비례
    비중 배율. 기본 1.0 = 균등(미배선/폴백, 후방호환 비트-동일). 배율 *산출*은
    노드(``SizeWeightScoreNode``), *곱하기*는 엔진 — NaN→1.0 폴백은 호출부 책임.
    """
    base_alloc = equity / max_positions if max_positions > 0 else 0.0
    base_alloc *= size_multiplier
    budget = min(base_alloc, cash)
    unit = entry_price * (1.0 + commission_pct)
    if unit <= 0 or budget <= 0:
        return 0
    return int(budget // unit)


def select_entries(
    *,
    rows: list[dict[str, Any]],
    sort_by_column: str | None,
    slots: int,
    exclude_tickers: set[str],
) -> list[dict[str, Any]]:
    """발굴 후보 중 진입 *선택 결정*: ``sort_by_column`` 내림차순(동점은
    입력 순서 보존 — 안정 정렬)으로 정렬 후, 보유/대기 중이 아닌 종목을
    ``slots``개까지 고른다. 다음 영업일·진입가 등 실행은 어댑터 몫.
    """
    if slots <= 0 or not rows:
        return []
    df = pd.DataFrame(rows)
    if sort_by_column and sort_by_column in df.columns:
        df = df.sort_values(
            sort_by_column, ascending=False, kind="mergesort"
        )
    selected: list[dict[str, Any]] = []
    seen = set(exclude_tickers)
    for cand in df.to_dict(orient="records"):
        if len(selected) >= slots:
            break
        ticker = cand["ticker"]
        if ticker in seen:
            continue
        selected.append(cand)
        seen.add(ticker)
    return selected
