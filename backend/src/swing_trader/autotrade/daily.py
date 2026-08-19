"""하루를 여닫는 두 알림 + 이상 감지 (S1 알림 4종의 ①③④).

## 상황판과 알림은 **같은 사실**을 본다

여기서 새로 계산하는 것은 없다. 계좌·보유·시황 게이트는 조종석 읽기 모델
(``cockpit.build_snapshot``)이 만든 **바로 그 스냅샷**에서 꺼내 문장으로
옮길 뿐이다. 같은 사실을 두 번 조립하면 상황판과 텔레그램이 서로 다른 말을
하게 되고, 그때 사용자는 둘 중 무엇을 믿을지 알 수 없게 된다.

덤으로 KIS 호출도 두 배가 되지 않는다 — 브리핑·마감 잡은 계좌를 **한 번**
보고, 그 조회가 곧 상황판 갱신이다(사용자가 아침에 앱을 열면 그날 값이 이미
있다).

## 잡 셋

| 시각 | 잡 | 하는 일 | KIS |
|---|---|---|---|
| 08:30 | 아침 브리핑 | 오늘 집행할 계획 · 계좌 · 시황 게이트 | 스냅샷 1벌 |
| 09:20 | 체결 후속 확인 | 09:05 발주분 중 안 붙은 잔량만 | 0 또는 1 |
| 16:00 | 마감 보고 | 오늘 매매 · 계좌 변화 · 보유 현황 | 체결 0~1 + 스냅샷 1벌 |

## 문구에 ``—``·``⚠``를 쓰지 않는 이유

한국어 Windows 콘솔은 cp949이고 거기엔 em dash도 경고 삼각형도 **없다**.
이 문자열들은 텔레그램(UTF-8)으로도 가고 로그로도 가는데, 로그가 콘솔에
닿는 순간이 사고 지점이다. 이 저장소에서 em dash 하나가 기동을 죽인 전력이
있어 새 문구는 처음부터 cp949 안에서 쓴다 — ``[주의]``·``[실패]``는 폰에서도
기호보다 잘 읽힌다. 회귀 테스트가 이 규약을 붙잡는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from ..cockpit.read_model import STATUS_ERROR
from ..cockpit.store import record_alert
from .order_window import KST, to_kst

_logger = logging.getLogger(__name__)

# 잡 시각 — 사용자 튜너블이 아닌 내부 운영 상수(15:40·09:05과 같은 급).
BRIEFING_HOUR, BRIEFING_MINUTE = 8, 30
FILL_CHECK_HOUR, FILL_CHECK_MINUTE = 9, 20
CLOSE_HOUR, CLOSE_MINUTE = 16, 0

# 발굴 잡이 이 일수보다 오래 안 돌았으면 "스케줄러가 죽었나"를 의심한다.
# 달력일 5일 = 금요일 발굴 후 다음 수요일. 주말(2일)과 웬만한 연휴를 덮으므로
# 오탐이 드물고, 진짜 정지는 확실히 걸린다. 영업일 달력을 KIS에 묻지 않는
# 이유는 08:30에는 오늘 일봉이 없어 "오늘은 휴장"이라는 거짓 음성이 나오고
# 그것이 캐시에 굳기 때문이다(발주 잡이 같은 이유로 요일만 본다).
STALE_DISCOVERY_DAYS = 5

_SECTION_LABEL = {
    "account": "계좌 조회",
    "positions": "보유 종목 조회",
    "market_gate": "시황 게이트 판정",
}

_GATE_LABEL = {True: "열림", False: "닫힘", None: "판정 불가"}

SIDE_LABEL = {"buy": "매수", "sell": "매도"}

__all__ = [
    "BRIEFING_HOUR",
    "BRIEFING_MINUTE",
    "CLOSE_HOUR",
    "CLOSE_MINUTE",
    "FILL_CHECK_HOUR",
    "FILL_CHECK_MINUTE",
    "Anomaly",
    "briefing_tick",
    "close_tick",
    "detect_anomalies",
    "fill_check_tick",
    "format_anomalies",
    "format_briefing",
    "format_close_report",
    "notify_anomalies",
]


# ── 문구 조립 헬퍼 ──────────────────────────────────────────────────────────


def _won(value: Any) -> str:
    """금액 한 줄. **모르는 값을 0으로 그리지 않는다.**"""
    if value is None:
        return "모름"
    return f"{float(value):,.0f}원"


def _account_lines(account: dict[str, Any]) -> list[str]:
    """계좌 두세 줄. 실패는 숨기지 않고 그렇게 말한다."""
    status = account.get("status")
    if status == STATUS_ERROR:
        return [f"계좌: [실패] {account.get('error') or '조회하지 못했습니다'}"]
    if status != "ok":
        return [f"계좌: {account.get('message') or '아직 조회한 적이 없습니다'}"]
    lines = [
        f"계좌: 평가 {_won(account.get('total_value'))} "
        f"(예수금 {_won(account.get('cash'))})"
    ]
    pnl = account.get("pnl_today")
    if pnl is None:
        lines.append("  전일 대비: 모름 (비교할 전일 기록이 아직 없습니다)")
    else:
        pct = account.get("pnl_today_pct")
        sign = "+" if pnl >= 0 else ""
        pct_text = f" ({sign}{float(pct) * 100:.2f}%)" if pct is not None else ""
        base = account.get("baseline_date")
        lines.append(
            f"  전일 대비: {sign}{float(pnl):,.0f}원{pct_text}"
            + (f" [{base} 기준]" if base else "")
        )
    return lines


def _gate_line(gate: dict[str, Any]) -> str:
    if gate.get("status") == STATUS_ERROR:
        return f"시황 게이트: [실패] {gate.get('error') or '판정하지 못했습니다'}"
    label = _GATE_LABEL.get(gate.get("open"), "판정 불가")
    reason = str(gate.get("reason") or "").strip()
    return f"시황 게이트: {label}" + (f"\n  {reason}" if reason else "")


def _plan_line(row: dict[str, Any]) -> str:
    side = SIDE_LABEL.get(str(row.get("side", "")), str(row.get("side", "")))
    from .fills import reason_label

    # ``is not None`` - 원장은 "모른다"(NULL)와 값을 갈라 갖고 있다. 여기서
    # falsy로 읽으면 0이 "가격을 모른다"로 접혀 그 구분이 되돌아간다.
    price = row.get("plan_price")
    at = f" (계획가 {float(price):,.0f}원)" if price is not None else ""
    return (
        f"  {side} {row.get('ticker')} {int(row.get('ordered_qty') or 0)}주{at}\n"
        f"    왜: {reason_label(row.get('intent_reason'))}"
    )


def format_briefing(
    *,
    day: date,
    snapshot: dict[str, Any],
    plan_rows: list[dict[str, Any]],
    stopped_reason: str | None,
    has_active_spec: bool,
) -> str:
    """08:30 아침 브리핑 — "오늘 무엇이 나갈 예정인가"에 먼저 답한다."""
    lines = [f"[아침 브리핑] {day.isoformat()}"]
    if stopped_reason:
        lines.append(f"[주의] 자동매매가 중지 상태입니다: {stopped_reason}")
        lines.append("  재활성 전까지 오늘 주문은 나가지 않습니다.")
    elif not has_active_spec:
        lines.append("[주의] 활성 스펙이 없습니다 - 오늘 발굴·발주 모두 무동작입니다.")
    if plan_rows:
        lines.append(f"오늘 09:05 집행 예정 {len(plan_rows)}건")
        lines.extend(_plan_line(r) for r in plan_rows)
        lines.append(
            "  (수량은 오늘 시가로 다시 계산합니다 - 위 수량은 어제 기준입니다)"
        )
    else:
        lines.append("오늘 집행 예정 주문: 없음 (어제 발굴이 고른 종목이 없습니다)")
    lines.extend(_account_lines(snapshot.get("account") or {}))
    lines.append(_gate_line(snapshot.get("market_gate") or {}))
    positions = snapshot.get("positions") or {}
    if positions.get("status") == STATUS_ERROR:
        lines.append(f"보유: [실패] {positions.get('error')}")
    else:
        items = positions.get("items") or []
        lines.append(f"보유 {len(items)}종목" if items else "보유: 없음")
    return "\n".join(lines)


def _executed_line(row: dict[str, Any]) -> str:
    from .fills import reason_label
    from .ledger import FILL_FILLED, FILL_PARTIAL

    side = SIDE_LABEL.get(str(row.get("side", "")), str(row.get("side", "")))
    status = str(row.get("submit_status", ""))
    fill_status = row.get("fill_status")
    qty = int(row.get("ordered_qty") or 0)
    if status == "submitted" and fill_status in (FILL_FILLED, FILL_PARTIAL):
        filled = int(row.get("filled_qty") or 0)
        # ``is not None`` - 위 ``_plan_line``과 같은 이유다.
        price = row.get("fill_price")
        head = (
            f"  {side} {row.get('ticker')} {filled}주 체결 @ "
            f"{float(price):,.0f}원" if price is not None else
            f"  {side} {row.get('ticker')} {filled}주 체결"
        )
        if fill_status == FILL_PARTIAL:
            head += f" (주문 {qty}주 중 일부)"
    elif status == "submitted":
        head = f"  {side} {row.get('ticker')} {qty}주 접수 (체결 미확인)"
    elif status == "rejected":
        head = f"  {side} {row.get('ticker')} {qty}주 [실패] 거부"
    elif status == "skipped":
        head = f"  {side} {row.get('ticker')} 건너뜀"
    elif status == "expired":
        head = f"  {side} {row.get('ticker')} 만료 (집행되지 못했습니다)"
    else:
        head = f"  {side} {row.get('ticker')} {qty}주 [{status}]"
    return f"{head}\n    왜: {reason_label(row.get('intent_reason'))}"


def _position_line(item: dict[str, Any]) -> str:
    name = item.get("name") or item.get("ticker")
    pnl, pnl_pct = item.get("pnl"), item.get("pnl_pct")
    if pnl is None:
        tail = "평가손익 모름 (현재가를 못 구했습니다)"
    else:
        sign = "+" if pnl >= 0 else ""
        pct = f" ({sign}{float(pnl_pct) * 100:.2f}%)" if pnl_pct is not None else ""
        tail = f"{sign}{float(pnl):,.0f}원{pct}"
    return f"  {name}({item.get('ticker')}) {int(item.get('qty') or 0)}주 · {tail}"


def format_close_report(
    *,
    day: date,
    snapshot: dict[str, Any],
    executed_rows: list[dict[str, Any]],
) -> str:
    """16:00 마감 보고 — 발굴 보고가 아니라 **손익 보고**다."""
    lines = [f"[장 마감] {day.isoformat()}"]
    if executed_rows:
        lines.append(f"오늘 매매 {len(executed_rows)}건")
        lines.extend(_executed_line(r) for r in executed_rows)
    else:
        lines.append("오늘 매매: 없음")
    lines.extend(_account_lines(snapshot.get("account") or {}))
    positions = snapshot.get("positions") or {}
    if positions.get("status") == STATUS_ERROR:
        lines.append(f"보유: [실패] {positions.get('error')}")
    else:
        items = positions.get("items") or []
        if items:
            lines.append(f"보유 {len(items)}종목")
            lines.extend(_position_line(i) for i in items)
        else:
            lines.append("보유: 없음")
    return "\n".join(lines)


# ── 이상 감지 (알림 ④) ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Anomaly:
    """조치가 필요할 수 있는 사실 1건. ``level``은 조종석 알림과 같은 어휘."""

    code: str
    level: str
    message: str


def detect_anomalies(
    *,
    now: datetime,
    snapshot: dict[str, Any] | None,
    stopped_reason: str | None,
    executed_rows: list[dict[str, Any]],
    last_processed_trade_day: date | None,
    unfilled: int = 0,
) -> list[Anomaly]:
    """"조용히 넘어가면 안 되는 것"만 골라낸다 — 정상은 여기 오지 않는다.

    판정 재료는 전부 **이미 조립된 사실**이다(스냅샷·원장 행). 여기서 KIS를
    부르지 않으므로 감지가 호출 예산을 늘리지 않는다.
    """
    today = to_kst(now).date()
    found: list[Anomaly] = []
    if stopped_reason:
        found.append(
            Anomaly(
                "autotrade_stopped",
                "error",
                f"자동매매가 중지 상태입니다: {stopped_reason}. "
                "재활성 전까지 발굴·발주 모두 무동작입니다.",
            )
        )
    for key, section in (snapshot or {}).items():
        if not isinstance(section, dict) or section.get("status") != STATUS_ERROR:
            continue
        label = _SECTION_LABEL.get(key)
        if label is None:
            continue
        found.append(
            Anomaly(
                f"data_error:{key}",
                "error",
                f"{label}에 실패했습니다: {section.get('error')}",
            )
        )
    rejected = [r for r in executed_rows if str(r.get("submit_status")) == "rejected"]
    if rejected:
        detail = ", ".join(
            f"{SIDE_LABEL.get(str(r.get('side')), str(r.get('side')))} {r.get('ticker')}"
            f"({str(r.get('intent_reason') or '사유 미기록')[:60]})"
            for r in rejected
        )
        found.append(
            Anomaly("order_rejected", "error", f"주문 {len(rejected)}건이 거부됐습니다: {detail}")
        )
    if unfilled:
        found.append(
            Anomaly(
                "unfilled",
                "warn",
                f"접수했으나 아직 체결되지 않은 주문이 {unfilled}건 있습니다.",
            )
        )
    stale = (
        last_processed_trade_day is None
        or (today - last_processed_trade_day).days > STALE_DISCOVERY_DAYS
    )
    if stale:
        seen = (
            last_processed_trade_day.isoformat()
            if last_processed_trade_day
            else "한 번도 없음"
        )
        found.append(
            Anomaly(
                "scheduler_stale",
                "warn",
                f"무인 발굴 잡이 최근에 돈 기록이 없습니다 (마지막 처리 거래일: {seen}). "
                "백엔드·스케줄러가 떠 있는지 확인하세요.",
            )
        )
    return found


def format_anomalies(day: date, items: list[Anomaly]) -> str:
    lines = [f"[이상] {day.isoformat()} {len(items)}건"]
    for a in items:
        tag = "[실패]" if a.level == "error" else "[주의]"
        lines.append(f"{tag} {a.message}")
    return "\n".join(lines)


def notify_anomalies(settings: Any, day: date, items: list[Anomaly]) -> bool:
    """이상만 따로 1건 보낸다 — 정상 보고에 섞으면 스크롤에 묻힌다."""
    from .report import send_notification

    if not items:
        return False
    text = format_anomalies(day, items)
    for a in items:
        record_alert(settings, a.level, a.message)
    return send_notification(settings, text, kind="이상")


# ── 잡 셸 (APScheduler cron·기동 catch-up·테스트 공유) ──────────────────────


def _moment(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(KST)


def _plan_rows(ledger: Any, today: date) -> list[dict[str, Any]]:
    """오늘 집행 대상 의도 — ``run_execution``의 ``due``와 **같은 규칙**이다.

    (의도일 < 오늘). 브리핑이 자기 식으로 고르면 "예고한 것과 나간 것"이
    갈린다.
    """
    from .execute import MAX_INTENT_AGE_DAYS

    rows = ledger.open_intents()
    out = []
    for r in rows:
        intent_day = date.fromisoformat(str(r["trade_date"]))
        if intent_day >= today:
            continue
        if (today - intent_day).days > MAX_INTENT_AGE_DAYS:
            continue  # 만료 대상 - 오늘 나가지 않는다
        out.append(r)
    return out


def briefing_tick(
    *,
    settings: Any,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    now: datetime | None = None,
    trigger: str = "cron",
) -> str:
    """08:30 아침 브리핑 — 오늘 나갈 것 · 계좌 · 시황 게이트."""
    from ..cockpit.hooks import refresh_snapshot
    from .report import send_notification
    from .scheduler import AutotradeStore

    moment = _moment(now)
    day = to_kst(moment).date()
    store = AutotradeStore(settings)
    _logger.info("아침 브리핑 틱 시작 - day=%s trigger=%s", day, trigger)
    if day.weekday() >= 5:
        _logger.info("아침 브리핑 무동작 - %s: 주말", day)
        return "not_business_day"
    try:
        spec = store.get_active_spec()
        stopped = store.get_stopped()
        plan = _plan_rows(ledger, day)
    except Exception as e:  # noqa: BLE001 — 알림 잡이 죽어도 트레이딩은 산다
        _logger.exception("아침 브리핑 실패 - day=%s", day)
        notify_anomalies(
            settings,
            day,
            [Anomaly("briefing_failed", "error", f"아침 브리핑 실패: {type(e).__name__}: {e}")],
        )
        return "tick_failed"
    if spec is None and not plan:
        # 자동매매를 아예 안 쓰는 사용자에게 매일 아침 같은 문구를 보내지
        # 않는다 - 그 소음이 정작 사고 알림을 묻는다.
        _logger.info("아침 브리핑 무동작 - %s: 활성 스펙도 집행 예정도 없음", day)
        return "no_active_spec"
    snapshot = refresh_snapshot(
        settings, trade_client=trade_client, data_source=data_source, now=moment
    ) or {}
    text = format_briefing(
        day=day,
        snapshot=snapshot,
        plan_rows=plan,
        stopped_reason=(stopped or {}).get("reason") if stopped else None,
        has_active_spec=spec is not None,
    )
    send_notification(settings, text, kind="아침 브리핑")
    record_alert(settings, "info", text)
    notify_anomalies(
        settings,
        day,
        detect_anomalies(
            now=moment,
            snapshot=snapshot,
            stopped_reason=(stopped or {}).get("reason") if stopped else None,
            executed_rows=[],
            last_processed_trade_day=_last_day(ledger),
        ),
    )
    _logger.info("아침 브리핑 틱 종료 - day=%s 계획=%d건", day, len(plan))
    return "ran"


def fill_check_tick(
    *,
    settings: Any,
    ledger: Any,
    trade_client: Any,
    now: datetime | None = None,
    trigger: str = "cron",
) -> str:
    """09:20 체결 후속 확인 — 09:05 발주분 중 **안 붙은 잔량만** 다시 묻는다.

    확인할 것이 없으면 KIS를 부르지 않는다(그날 주문이 없었으면 호출 0).
    """
    from .fills import notify_fills, reconcile_fills

    moment = _moment(now)
    day = to_kst(moment).date()
    if day.weekday() >= 5:
        return "not_business_day"
    rec = reconcile_fills(ledger=ledger, trade_client=trade_client, now=moment)
    if rec.checked == 0:
        return "nothing_to_check"
    notify_fills(settings, rec)
    if rec.error:
        notify_anomalies(
            settings, day, [Anomaly("fill_check_failed", "error", rec.error)]
        )
        return "tick_failed"
    if rec.still_open:
        notify_anomalies(
            settings,
            day,
            detect_anomalies(
                now=moment,
                snapshot=None,
                stopped_reason=None,
                executed_rows=[],
                last_processed_trade_day=_last_day(ledger),
                unfilled=len(rec.still_open),
            ),
        )
    _logger.info(
        "체결 후속 확인 종료 - day=%s trigger=%s 신규체결=%d 잔여=%d",
        day,
        trigger,
        len(rec.newly_filled),
        len(rec.still_open),
    )
    return "ran"


def close_tick(
    *,
    settings: Any,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    now: datetime | None = None,
    trigger: str = "cron",
) -> str:
    """16:00 마감 보고 — 오늘 매매 · 계좌 변화 · 보유 현황.

    체결을 **먼저** 확인한다: 그러지 않으면 보고가 "접수 3건"으로 끝나고
    정작 사용자가 알고 싶은 "얼마에 샀나"가 빠진다.
    """
    from ..cockpit.hooks import refresh_snapshot
    from .fills import reconcile_fills
    from .report import send_notification
    from .scheduler import AutotradeStore

    moment = _moment(now)
    day = to_kst(moment).date()
    _logger.info("마감 보고 틱 시작 - day=%s trigger=%s", day, trigger)
    if day.weekday() >= 5:
        _logger.info("마감 보고 무동작 - %s: 주말", day)
        return "not_business_day"
    store = AutotradeStore(settings)
    try:
        spec = store.get_active_spec()
        stopped = store.get_stopped()
        rec = reconcile_fills(ledger=ledger, trade_client=trade_client, now=moment)
        executed = ledger.executed_on(day)
    except Exception as e:  # noqa: BLE001
        _logger.exception("마감 보고 실패 - day=%s", day)
        notify_anomalies(
            settings,
            day,
            [Anomaly("close_failed", "error", f"마감 보고 실패: {type(e).__name__}: {e}")],
        )
        return "tick_failed"
    if spec is None and not executed:
        _logger.info("마감 보고 무동작 - %s: 활성 스펙도 오늘 매매도 없음", day)
        return "no_active_spec"
    snapshot = refresh_snapshot(
        settings, trade_client=trade_client, data_source=data_source, now=moment
    ) or {}
    text = format_close_report(day=day, snapshot=snapshot, executed_rows=executed)
    send_notification(settings, text, kind="마감 보고")
    record_alert(settings, "info", text)
    anomalies = detect_anomalies(
        now=moment,
        snapshot=snapshot,
        stopped_reason=(stopped or {}).get("reason") if stopped else None,
        executed_rows=executed,
        last_processed_trade_day=_last_day(ledger),
        unfilled=len(rec.still_open),
    )
    if rec.error:
        anomalies.insert(0, Anomaly("fill_check_failed", "error", rec.error))
    notify_anomalies(settings, day, anomalies)
    _logger.info("마감 보고 틱 종료 - day=%s 매매=%d건", day, len(executed))
    return "ran"


def _last_day(ledger: Any) -> date | None:
    """마지막 처리 거래일 — 관측용이라 실패는 삼킨다(None = 모른다)."""
    try:
        return ledger.last_processed_trade_day()
    except Exception:  # noqa: BLE001
        _logger.exception("마지막 처리 거래일 조회 실패")
        return None


def next_daily_job(now: datetime) -> dict[str, Any]:
    """다음에 돌 알림 잡 (조종석 표시용) — 주말은 건너뛴다."""
    moment = to_kst(now)
    for offset in range(0, 8):
        day = moment.date() + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        for name, hour, minute in (
            ("아침 브리핑", BRIEFING_HOUR, BRIEFING_MINUTE),
            ("체결 확인", FILL_CHECK_HOUR, FILL_CHECK_MINUTE),
            ("마감 보고", CLOSE_HOUR, CLOSE_MINUTE),
        ):
            at = datetime.combine(day, datetime.min.time(), tzinfo=KST).replace(
                hour=hour, minute=minute
            )
            if at > moment:
                return {"name": name, "at": at.isoformat()}
    return {"name": "아침 브리핑", "at": None}  # pragma: no cover
