"""체결 확인 — 원장이 "접수"까지만 알던 자리를 KIS 진실로 메운다 (S1 #2).

## 왜 이 모듈이 S1의 진짜 일감인가

발주 잡은 주문을 **접수**시키고 ``submit_status="submitted"``를 적고 끝난다.
거기까지가 로컬이 아는 전부라, 조종석의 ``orders_today[].price``는 *계획
기준가*였고 상태는 *접수*였다. "3주 샀다"는 알림을 보내려면 **실제로 몇 주가
얼마에 붙었는지**를 물어야 하고, 그것을 아는 곳은 KIS 당일 주문체결조회
(``VTTC0081R``) 하나뿐이다.

## "즉시"를 어떻게 구현하는가 — 폴링하지 않는다

세 가지 후보가 있었다.

| 방식 | KIS 호출 | 채택 |
|---|---|---|
| 발주 직후 1회 확인 | 주문 낸 날만 1 | ✔ 주 경로 |
| 짧은 폴링(수 초마다) | 분당 수 회 | ✘ |
| 장중 주기 확인 | 장중 내내 | ✘ |

폴링을 버린 근거가 둘이다. ① 이 저장소의 기록된 선호가 "무거운 작업의 자동
트리거 거부 — 명시적 실행 + 결과 캐시"다. ② 우리 주문은 **개장 직후 시장가**
라 사실상 즉시 체결된다 — 폴링이 벌어 오는 정보량이 거의 0이다.

그렇다고 0은 아니다(호가 공백·상한가·거래정지면 잔량이 남는다). 그 0이 아닌
꼬리를 **세 지점의 확인**으로 덮는다:

1. 발주 직후 (``execute.run_execution`` 끝) — "체결 즉시" 알림이 여기서 난다
2. 09:20 후속 1회 — 1번에서 안 붙은 잔량만 대상
3. 16:00 마감 보고 직전 — 그날의 마지막 진실

**세 지점 모두 ``unconfirmed_fills``가 비면 KIS를 부르지 않는다.** 주문이
없던 날의 KIS 호출은 0건이고, 있던 날도 하루 최대 3건이다. 그리고 한 번의
``recent_fills()``가 그날 주문 **전부**를 돌려주므로 종목 수와 무관하다.

이 모듈은 **절대 raise하지 않는다** — 관측 장치가 트레이딩을 깨뜨리는 것은
본말전도이며, 저장소의 다른 관측 코드와 같은 규칙이다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .ledger import FILL_FILLED, FILL_PARTIAL, FILL_UNFILLED
from .order_window import to_kst

_logger = logging.getLogger(__name__)

__all__ = [
    "ConfirmedFill",
    "FillReconciliation",
    "format_fill_report",
    "notify_fills",
    "reason_label",
    "reconcile_fills",
]

# 확인 1회가 읽는 당일 체결 행 수 상한. 하루 주문이 이보다 많아지는 것은
# 전황식(최대 보유 5~10종목)에서 일어나지 않지만, 무인 경로가 무한정 커지는
# 응답을 들고 있지 않도록 못을 박아 둔다.
FILL_QUERY_LIMIT = 100

# 원장 ``intent_reason``의 코드 → 사람이 읽을 한 줄. 청산 코드는 노드가
# 적는 것이고(`decide_exit`·계좌 차단기), 진입은 발굴 잡이 문장으로 적는다.
_REASON_LABEL = {
    "stop_loss": "손절선 도달",
    "take_profit": "익절선 도달",
    "account_block": "계좌 손실 차단기 발동",
}

SIDE_LABEL = {"buy": "매수", "sell": "매도"}


def reason_label(raw: Any) -> str:
    """"왜 샀는지 / 왜 팔았는지" 한 줄. 없으면 **지어내지 않고** 그렇게 말한다."""
    text = str(raw or "").strip()
    if not text:
        return "사유 기록 없음"
    return _REASON_LABEL.get(text, text)


@dataclass(frozen=True)
class ConfirmedFill:
    """확인한 주문 1건의 현재 상태 — 접수분과 체결분을 **다른 필드로** 든다."""

    trade_date: date
    ticker: str
    side: str
    ordered_qty: int
    filled_qty: int
    fill_price: float
    status: str
    reason: str

    @property
    def is_filled(self) -> bool:
        return self.status == FILL_FILLED


@dataclass
class FillReconciliation:
    """확인 1회의 결과 — 알림·로그·테스트가 공유하는 값."""

    day: date
    checked: int = 0
    # 이번 확인에서 **실제로 나간** KIS 호출 수. 0이면 물어볼 것이 없었다는 뜻.
    kis_calls: int = 0
    newly_filled: tuple[ConfirmedFill, ...] = field(default_factory=tuple)
    still_open: tuple[ConfirmedFill, ...] = field(default_factory=tuple)
    error: str | None = None

    @property
    def notable(self) -> bool:
        """알릴 값어치가 있는가 — 새 체결이 붙었거나 확인이 실패했을 때."""
        return bool(self.newly_filled) or self.error is not None


def _row_fill(row: dict[str, Any], fill: dict[str, Any] | None) -> tuple[int, float, str]:
    """(체결수량, 체결단가, 상태). 매칭 행이 없으면 **미체결**이지 모름이 아니다.

    조회는 성공했고 그 주문번호가 체결 목록에 없다 = 아직 한 주도 안 붙었다.
    ``recent_fills``가 ``tot_ccld_qty > 0``만 돌려주기 때문이다.
    """
    ordered = int(row.get("ordered_qty") or 0)
    if fill is None:
        return 0, 0.0, FILL_UNFILLED
    qty = int(fill.get("filled_qty") or 0)
    price = float(fill.get("avg_price") or 0.0)
    if qty <= 0:
        return 0, 0.0, FILL_UNFILLED
    return qty, price, (FILL_FILLED if qty >= ordered else FILL_PARTIAL)


def reconcile_fills(
    *, ledger: Any, trade_client: Any, now: datetime
) -> FillReconciliation:
    """접수한 주문의 체결을 KIS에 확인해 원장에 적는다 — **raise하지 않는다.**

    확인할 것이 없으면 KIS를 부르지 않는다(``kis_calls=0``). 조회가 실패하면
    ``error``로 남기고 원장은 손대지 않는다 — 실패를 "미체결"로 적으면 모름이
    사실로 굳는다.
    """
    day = to_kst(now).date()
    rec = FillReconciliation(day=day)
    try:
        rows = ledger.unconfirmed_fills(day)
    except Exception as e:  # noqa: BLE001 — 관측이 트레이딩을 깨선 안 된다
        _logger.exception("체결 확인 실패 - 원장 조회 (%s)", day)
        rec.error = f"원장 조회 실패 - {type(e).__name__}: {e}"
        return rec
    rec.checked = len(rows)
    if not rows:
        _logger.info("체결 확인 생략 - %s: 확인할 접수 주문 없음 (KIS 호출 0)", day)
        return rec
    if trade_client is None:
        rec.error = (
            "KIS 모의 주문 클라이언트 미설정(KIS_TRADE_*) - "
            f"접수 주문 {len(rows)}건의 체결을 확인할 수단이 없습니다."
        )
        _logger.error("체결 확인 불가 - %s: %s", day, rec.error)
        return rec
    try:
        fills = trade_client.recent_fills(limit=FILL_QUERY_LIMIT)
        rec.kis_calls = 1
    except Exception as e:  # noqa: BLE001
        _logger.exception("체결 확인 실패 - KIS 당일 체결 조회 (%s)", day)
        rec.error = f"KIS 당일 체결 조회 실패 - {type(e).__name__}: {e}"
        return rec

    by_order_no = {str(f.get("order_no", "")): f for f in fills if f.get("order_no")}
    newly: list[ConfirmedFill] = []
    still: list[ConfirmedFill] = []
    for row in rows:
        order_no = str(row.get("kis_order_no") or "")
        qty, price, status = _row_fill(row, by_order_no.get(order_no))
        before = int(row.get("filled_qty") or 0)
        entry = ConfirmedFill(
            trade_date=date.fromisoformat(str(row["trade_date"])),
            ticker=str(row["ticker"]),
            side=str(row["side"]),
            ordered_qty=int(row.get("ordered_qty") or 0),
            filled_qty=qty,
            fill_price=price,
            status=status,
            reason=str(row.get("intent_reason") or ""),
        )
        try:
            ledger.record_fill(
                entry.trade_date,
                entry.ticker,
                filled_qty=qty,
                fill_price=price,
                fill_status=status,
                checked_at=now,
            )
        except Exception:  # noqa: BLE001 — 한 행 기록 실패가 나머지를 막지 않는다
            _logger.exception(
                "체결 기록 실패 - %s %s", entry.trade_date.isoformat(), entry.ticker
            )
        # **새로 붙은 만큼**이 있을 때만 "체결됐다"고 알린다. 09:20·16:00
        # 재확인이 같은 체결을 매번 다시 알리면 알림이 소음이 된다.
        if qty > before:
            newly.append(entry)
        if status != FILL_FILLED:
            still.append(entry)
    rec.newly_filled = tuple(newly)
    rec.still_open = tuple(still)
    _logger.info(
        "체결 확인 완료 - %s 대상=%d 신규체결=%d 잔여=%d KIS호출=%d",
        day,
        rec.checked,
        len(newly),
        len(still),
        rec.kis_calls,
    )
    return rec


def _fill_line(f: ConfirmedFill) -> str:
    side = SIDE_LABEL.get(f.side, f.side)
    price = f"{f.fill_price:,.0f}원" if f.fill_price else "체결가 미확인"
    partial = "" if f.is_filled else f" (주문 {f.ordered_qty}주 중 일부)"
    return (
        f"{side} {f.ticker} {f.filled_qty}주 @ {price}{partial}\n"
        f"  왜: {reason_label(f.reason)}"
    )


def format_fill_report(rec: FillReconciliation) -> str:
    """"체결 즉시" 알림 문구 — 폰에서 한 화면에 읽히도록 짧게."""
    lines = [f"[체결] {rec.day.isoformat()}"]
    if rec.error:
        lines.append(f"[실패] 체결을 확인하지 못했습니다: {rec.error}")
        return "\n".join(lines)
    if not rec.newly_filled:
        lines.append("새로 체결된 주문이 없습니다.")
    for f in rec.newly_filled:
        lines.append(_fill_line(f))
    if rec.still_open:
        lines.append(
            f"[주의] 아직 안 붙은 주문 {len(rec.still_open)}건: "
            + ", ".join(f"{SIDE_LABEL.get(f.side, f.side)} {f.ticker}" for f in rec.still_open)
        )
    return "\n".join(lines)


def notify_fills(settings: Any, rec: FillReconciliation) -> bool:
    """체결 결과를 텔레그램으로 1건 — 알릴 것이 없으면 조용하다."""
    from .report import send_notification

    if not rec.notable:
        return False
    return send_notification(settings, format_fill_report(rec), kind="체결")
