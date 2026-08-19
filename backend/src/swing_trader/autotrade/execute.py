"""발주 잡 — 익일 개장 직후 ``pending`` 의도 집행 (ADR 0005 개정 2026-08-18).

**왜 별도 잡인가.** 발굴은 *확정 일봉*이 있어야 하니 15:40이고, 시장가 주문은
정규장(~15:30) 안에서만 낼 수 있다. 한 실행이 둘을 동시에 만족할 수 없다 —
직전 작업이 넣은 두 가드(기동 catch-up의 "EOD 이후" 조건과
``OrderWindowGuard``의 "정규장 안" 조건)가 서로를 배제해 무인 경로의 발주가
매일 전량 차단된 것이 그 모순의 증거다. ADR 0005 §3은 처음부터 답을 적어
뒀다 — *"장 마감 후 1회 발굴 → **익일** 시장가 진입"*. 이 모듈이 그 "익일"이다.

**이 잡은 파이프라인을 돌리지 않는다.** 판정은 어제 끝났다. 여기서 하는 일은
원장의 의도를 KIS에 옮기는 것뿐이고, 그래서 발굴 규칙·노드·스펙 해석이 전혀
필요 없다. 규칙 엔진 재실행은 오히려 위험하다(개장 직후엔 오늘 일봉이 미완성
이라 판정이 달라진다) — 의도는 **어제 확정된 계약**으로 취급한다.

집행 시점이 백테스트 기본값 ``entry_rule="next_day_open"``과 같아지는 것이
이 분리의 목적이다. 사이징 기준가도 같은 이유로 여기서 D+1 시가로 다시
계산한다(감사 §4-2) — 시가를 못 구하면 발굴이 계산해 둔 수량으로 폴백한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..data_sources.errors import DataSourceError
from ..nodes.rule_engine import decide_qty
from .order_window import KST, OrderWindowGuard, in_session, to_kst

_logger = logging.getLogger(__name__)

# 개장(09:00) 직후 몇 분. 0분이 아닌 이유는 동시호가 직후의 시가 확정·호가
# 안정과 KIS 세션 준비에 여유를 두기 위해서다. 너무 늦추면 백테스트의
# "다음날 시가" 가정에서 멀어지므로 **5분**으로 짧게 잡는다 — 15:40과 같이
# 사용자 튜너블 아닌 내부 운영 상수.
OPEN_HOUR = 9
OPEN_MINUTE = 5

# 의도가 살아 있는 최대 **달력일** 수. 3 = 금요일 발굴 → 월요일 집행(3일)을
# 정확히 덮는 최소값이다. 이보다 오래된 의도를 집행하지 않는 근거:
# 전황식은 평균 보유가 이틀도 안 되는 짧은 익절 누적 전략이라 며칠 묵은
# 신호는 *미뤄진* 게 아니라 *없어진* 것이고(ADR 0005 개정 S4가 빠뜨린
# 거래일에 대해 이미 내린 판단), 무인으로 묵은 신호를 일괄 주문하는 것은
# §15가 금지한 미관측 위험이다. 놓친 청산 의도도 안전하다 — 다음 EOD가
# 같은 보유분을 다시 판정해 새 의도를 만든다.
MAX_INTENT_AGE_DAYS = 3

__all__ = [
    "MAX_INTENT_AGE_DAYS",
    "OPEN_HOUR",
    "OPEN_MINUTE",
    "ExecutionOutcome",
    "is_after_open",
    "run_execution",
]


@dataclass
class ExecutionOutcome:
    """발주 잡 1회의 결과 — 로그·알림·테스트가 공유하는 값."""

    trade_day: date
    result: str
    submitted: int = 0
    rejected: int = 0
    expired: int = 0
    skipped: int = 0
    error: str | None = None
    trigger: str = "cron"
    details: tuple[str, ...] = ()

    @property
    def touched(self) -> int:
        return self.submitted + self.rejected + self.expired + self.skipped


def is_after_open(now: datetime) -> bool:
    """지금이 그날의 발주 시각(09:05 KST)을 지났는가."""
    n = to_kst(now)
    return (n.hour, n.minute) >= (OPEN_HOUR, OPEN_MINUTE)


def _intent_date(row: dict[str, Any]) -> date:
    return date.fromisoformat(str(row["trade_date"]))


def _held_qty(held: list[dict[str, Any]], ticker: str) -> int:
    for p in held:
        if str(p["ticker"]) == ticker:
            return int(p["qty"])
    return 0


def _open_price(data_source: Any, ticker: str, day: date) -> float | None:
    """D+1 시가 — 사이징 재계산 기준가. 못 구하면 None(폴백 신호).

    개장 직후의 오늘 봉은 *미완성*이지만 ``open`` 하나는 이미 확정이다(시초가는
    동시호가로 정해지고 변하지 않는다). 미완성 봉이 디스크에 굳는 문제는
    ``CachedDataSource``가 확정 경계(18:00 KST)로 이미 막아 둔다.
    """
    if data_source is None:
        return None
    try:
        df = data_source.get_ohlcv([ticker], day, day)
    except Exception:  # noqa: BLE001 — 시세 실패가 집행을 통째로 깨선 안 된다
        _logger.exception("발주 사이징 시가 조회 실패 — %s %s", day, ticker)
        return None
    if len(df) == 0:
        return None
    try:
        price = float(df.iloc[0]["open"])
    except (KeyError, TypeError, ValueError):
        return None
    return price if price > 0 else None


def _resize_buy(
    row: dict[str, Any], open_price: float | None, cash: float, equity: float
) -> tuple[int, str, float]:
    """매수 수량 재계산 — D+1 시가 기준(감사 §4-2). (수량, 근거, 기준가) 반환.

    사이징 입력(max_positions·commission_pct·비중 배율)은 **의도가 실어 온
    것**을 쓴다. 활성 스펙을 다시 읽으면 그 사이 사용자가 바꾼 스펙이 적용돼
    "내가 판단한 것과 다른 수량"이 나간다 — 의도는 어제 확정된 계약이다.
    """
    planned = int(row["ordered_qty"])
    plan_price = float(row.get("plan_price") or 0.0)
    mp = row.get("max_positions")
    if open_price is None or not mp:
        return planned, "계획 수량(시가 미확보)", plan_price
    qty = decide_qty(
        equity=equity,
        cash=cash,
        entry_price=open_price,
        max_positions=int(mp),
        commission_pct=float(row.get("commission_pct") or 0.0),
        size_multiplier=float(row.get("size_multiplier") or 1.0),
    )
    return qty, f"시가 {open_price:.0f} 재계산", open_price


def run_execution(
    *,
    now: datetime,
    store: Any,
    ledger: Any,
    trade_client: Any,
    data_source: Any = None,
) -> ExecutionOutcome:
    """``pending`` 의도를 집행한다 — 순수에 가까운 결정자.

    ``run_eod``와 같은 형태(주입된 now·달력 비의존·APScheduler 비의존)라
    cron·기동 catch-up·단위 테스트 3곳이 공유한다.

    **영업일 판정에 KIS 달력을 쓰지 않는다.** 09:05에는 오늘 일봉이 아직
    없어 ``get_business_days(오늘, 오늘)``이 빈 목록을 돌려줄 수 있고, 그
    거짓 음성은 그날 발주를 통째로 없앤다 — 조용한 실패를 지우는 작업에서
    새 조용한 실패를 만드는 셈이다. 대신 주말은 요일로 확실히 거르고, 공휴일은
    KIS 거부로 드러난다(원장 ``rejected`` + 알림 — 은폐 0). 다음 EOD가
    같은 판정을 다시 만들므로 자가치유된다.
    """
    today = to_kst(now).date()
    outcome = ExecutionOutcome(trade_day=today, result="ran")
    if store.get_active_spec() is None:
        outcome.result = "no_active_spec"
        _logger.info("발주 무동작 — %s: 활성 스펙 없음", today)
        return outcome
    stopped = store.get_stopped()
    if stopped is not None:
        outcome.result = "stopped"
        outcome.error = stopped.get("reason")
        _logger.warning(
            "발주 무동작 — %s: 자동매매 중지 상태 (사유=%s)",
            today,
            stopped.get("reason"),
        )
        return outcome
    if today.weekday() >= 5:
        outcome.result = "not_business_day"
        _logger.info("발주 무동작 — %s: 주말", today)
        return outcome
    if not (in_session(now) and is_after_open(now)):
        # 의도를 **남겨 둔다**. 여기서 집행을 시도하면 OrderWindowGuard가
        # DataSourceError를 던지고 그 의도는 rejected로 소각된다 — 장 밖
        # 기동 한 번이 그날 매매를 없애는 경로다.
        outcome.result = "outside_session"
        _logger.info(
            "발주 건너뜀 — %s: 발주 창(%02d:%02d~15:30 KST) 밖 (now=%s). "
            "의도는 그대로 둔다.",
            today,
            OPEN_HOUR,
            OPEN_MINUTE,
            to_kst(now).strftime("%H:%M"),
        )
        return outcome
    rows = ledger.open_intents()
    due = [r for r in rows if _intent_date(r) < today]
    if not due:
        outcome.result = "nothing_pending"
        _logger.info(
            "발주 무동작 — %s: 집행할 의도 없음 (미집행 %d건, 전부 오늘 의도)",
            today,
            len(rows),
        )
        return outcome
    if trade_client is None:
        # 조용히 넘기지 않는다 — 의도는 쌓이는데 계좌엔 아무것도 안 나가는
        # 상태가 무기한 지속되는 것이 이 감사가 지적한 바로 그 실패 형태다.
        outcome.result = "no_trade_client"
        outcome.error = (
            f"KIS 모의 주문 클라이언트 미설정(KIS_TRADE_*) — 집행 대기 "
            f"의도 {len(due)}건"
        )
        _logger.error("발주 불가 — %s: %s", today, outcome.error)
        return outcome

    # 만료 — 집행 전에 먼저 닫는다. 그래야 "왜 안 샀나"가 원장 상태로 남는다.
    fresh: list[dict[str, Any]] = []
    for row in due:
        age = (today - _intent_date(row)).days
        if age > MAX_INTENT_AGE_DAYS:
            ledger.finalize_intent(
                _intent_date(row),
                str(row["ticker"]),
                status="expired",
                executed_date=today,
            )
            outcome.expired += 1
            outcome.details += (
                f"만료 {row['side']} {row['ticker']} ({age}일 묵음)",
            )
        else:
            fresh.append(row)

    # 가드는 **집행 판정과 같은 시계**를 봐야 한다 — 벽시계를 따로 보면
    # 주입된 now로 "장중"이라 판정해 놓고 가드가 "장 밖"이라며 의도를
    # 거부로 소각하는 어긋남이 생긴다(테스트에서 그대로 재현된다).
    guard = OrderWindowGuard(trade_client, now_fn=lambda: now)
    held = trade_client.inquire_balance()
    cash_summary = trade_client.inquire_cash_balance()
    cash = float(cash_summary["cash"])
    equity = float(cash_summary["equity"])
    # 매도 먼저 — 청산 대금이 같은 날 매수의 현금 제약을 푸는 방향이고,
    # 백테스트도 청산을 먼저 처리한다(sim/live 순서 일치).
    for row in sorted(fresh, key=lambda r: 0 if r["side"] == "sell" else 1):
        d, ticker, side = _intent_date(row), str(row["ticker"]), str(row["side"])
        if not ledger.claim_intent(d, ticker):
            continue  # 다른 실행이 이미 가져갔다 — 일 경계를 넘는 멱등의 실체
        if trade_client.has_order_today(ticker):
            # 선점 직후 crash로 결과를 못 적은 경우의 안전망(ADR 0005 S3의
            # "로컬 의도 ∪ KIS 당일 ccld"를 의도 집행에 그대로 적용).
            ledger.finalize_intent(
                d, ticker, status="skipped", executed_date=today,
                reason="이미 당일 주문 있음",
            )
            outcome.skipped += 1
            outcome.details += (f"건너뜀 {side} {ticker} (당일 주문 존재)",)
            continue
        if side == "sell":
            qty, note, unit_price = (
                min(int(row["ordered_qty"]), _held_qty(held, ticker)),
                "보유 수량 기준",
                0.0,
            )
        else:
            qty, note, unit_price = _resize_buy(
                row, _open_price(data_source, ticker, today), cash, equity
            )
        if qty < 1:
            reason = (
                "보유 없음" if side == "sell" else f"현금 부족 ({note})"
            )
            ledger.finalize_intent(
                d, ticker, status="skipped", qty=0, executed_date=today,
                reason=reason,
            )
            outcome.skipped += 1
            outcome.details += (f"건너뜀 {side} {ticker} ({reason})",)
            continue
        order_fn = (
            guard.order_cash_sell if side == "sell" else guard.order_cash_buy
        )
        try:
            od = order_fn(ticker, qty)
        except DataSourceError as e:
            # 거부 사유를 남긴다(상한가·잔고부족·휴장 등 낙관 실증의 본체).
            # 길이만 자른다 — 원장 행과 알림 한 줄이 통제 불능이 되지 않게.
            ledger.finalize_intent(
                d, ticker, status="rejected", qty=qty, executed_date=today,
                reason=str(e)[:300],
            )
            outcome.rejected += 1
            outcome.details += (f"거부 {side} {ticker} {qty}주",)
            continue
        order_no = str((od.get("output") or {}).get("ODNO", ""))
        ledger.finalize_intent(
            d, ticker, status="submitted", kis_order_no=order_no, qty=qty,
            executed_date=today,
        )
        outcome.submitted += 1
        outcome.details += (f"제출 {side} {ticker} {qty}주 ({note})",)
        if side == "buy":
            # 다음 종목 사이징을 위한 보수적 현금 차감 — **실제로 사이징에 쓴
            # 기준가**로 뺀다(계획가로 빼면 재계산의 의미가 사라진다). 실 체결과의
            # 미세 차이는 다음 실행의 KIS 재조회가 흡수한다(ADR 0005 §14).
            cash -= qty * unit_price
    _logger.info(
        "발주 완료 — %s 제출=%d 거부=%d 만료=%d 건너뜀=%d",
        today,
        outcome.submitted,
        outcome.rejected,
        outcome.expired,
        outcome.skipped,
    )
    return outcome


def execution_tick(
    *,
    settings: Any,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    now: datetime | None = None,
    trigger: str = "cron",
) -> str:
    """APScheduler cron·기동 catch-up이 호출하는 얇은 셸 — ``eod_tick``과 대칭.

    발굴 결과와 발주 결과는 **다른 사건**이라 로그·알림도 따로 남긴다.
    """
    from .report import notify_execution
    from .scheduler import AutotradeStore

    moment = now if now is not None else datetime.now(KST)
    day = to_kst(moment).date()
    store = AutotradeStore(settings)
    _logger.info(
        "발주 틱 시작 — day=%s trigger=%s now=%s",
        day,
        trigger,
        to_kst(moment).isoformat(),
    )
    try:
        outcome = run_execution(
            now=moment,
            store=store,
            ledger=ledger,
            trade_client=trade_client,
            data_source=data_source,
        )
        outcome.trigger = trigger
    except Exception as e:  # noqa: BLE001 — 어떤 실패도 조용히 사라지지 않는다
        # ADR 0005 개정 S4의 실패 판별자를 그대로 적용한다 — "실행을 시도했는데
        # raise 했는가". 개별 주문 거부는 여기까지 오지 않는다(의도별로 원장에
        # rejected로 닫힌다). 여기 도달하는 것은 잔고 조회·원장 같은 기반
        # 실패이고, transient는 ADR 0004 transport가 이미 흡수했으므로 회복
        # 불가로 보고 **즉시 전역 중지 + 표면화**한다(무한재시도·은폐 금지).
        _logger.exception("발주 틱 실패 — day=%s: 자동매매를 중지한다", day)
        try:
            store.set_stopped(str(e) or type(e).__name__)
        except Exception:  # noqa: BLE001 — 중지 기록 실패도 알림을 막지 않는다
            _logger.exception("트레이딩 중지 기록 실패 — day=%s", day)
        outcome = ExecutionOutcome(
            trade_day=day,
            result="stopped_on_error",
            error=f"{type(e).__name__}: {e}",
            trigger=trigger,
        )
    _logger.info(
        "발주 틱 종료 — day=%s trigger=%s result=%s 제출=%d 거부=%d "
        "만료=%d 건너뜀=%d",
        day,
        trigger,
        outcome.result,
        outcome.submitted,
        outcome.rejected,
        outcome.expired,
        outcome.skipped,
    )
    notify_execution(settings, outcome)
    # 체결 확인 (S1 #2) — **발주 직후가 "즉시"의 실체다.** 시장가 개장 주문은
    # 보통 바로 붙지만 0은 아니라, 여기서 한 번 묻고(KIS 호출 1) 안 붙은
    # 잔량은 09:20 후속 잡·16:00 마감 보고가 다시 본다. 폴링하지 않는 이유는
    # `fills` 모듈 docstring 참조. 제출이 0건이면 아예 묻지 않는다.
    if outcome.submitted:
        from .fills import notify_fills, reconcile_fills

        rec = reconcile_fills(
            ledger=ledger, trade_client=trade_client, now=moment
        )
        notify_fills(settings, rec)
    # 조종석 — 발굴 틱과 대칭. 집행한 날(result="ran")은 방금 잔고를 봤으므로
    # 스냅샷을 그 값으로 갈아 끼운다(사용자가 아침에 앱을 열면 그날 값이 보인다).
    from ..cockpit.hooks import after_tick
    from .report import format_execution_report, should_notify_execution

    after_tick(
        settings,
        outcome,
        message=format_execution_report(outcome),
        notable=should_notify_execution(outcome),
        trade_client=trade_client,
        data_source=data_source,
        now=moment,
    )
    return outcome.result
