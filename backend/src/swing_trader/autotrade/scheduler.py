"""S4 EOD 스케줄러 — 무인 자동매매 **발굴 잡** (ADR 0005 개정 2026-05-20 S4).

``AutotradeStore``: 자동매매 활성 스펙·트레이딩 중지 상태를 기존
SettingsStore 2키로 영속(새 메커니즘 0). ``run_eod``: 장마감 자격 판정
+ 활성 스펙 실행 — APScheduler·실시간 비의존 순수 함수(cron·기동
catch-up·단위 테스트 3곳 공유).

**이 모듈은 판정만 한다** (ADR 0005 개정 2026-08-18). 15:40 확정 일봉으로
진입·청산을 결정해 원장에 ``pending`` 의도로 적고 끝낸다 — 시장가 주문은
정규장(~15:30) 안에서만 낼 수 있어 이 시각에 나갈 수 없기 때문이다.
집행은 익일 개장 직후 `execute.run_execution`이 맡는다. 그 결과 실거래
진입 시점이 백테스트 기본값 ``entry_rule="next_day_open"``과 일치한다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from .order_window import KST, OrderWindowGuard, to_kst
from .report import TRIGGER_CRON, EodOutcome, notify_eod

_logger = logging.getLogger(__name__)

_KEY_ACTIVE_SPEC = "active_autotrade_spec"
_KEY_STOPPED = "autotrade_stopped"
# 활성 스펙의 **라벨** — 활성화 시점의 캔버스 키와 그 시각. 스펙 본문과
# **다른 키**에 두는 것이 이 설계의 핵심이다. 자세한 이유는
# ``AutotradeStore.set_active_spec`` 주석 참조.
_KEY_ACTIVE_SPEC_LABEL = "active_autotrade_spec_label"

# KSE 정규장 15:30 마감 + 일봉 확정 버퍼. 사용자 튜너블 아님(내부
# 운영값) — 상수로 둔다(ADR 0005 개정 S4). TZ=Asia/Seoul(stdlib).
# KST는 order_window와 한 벌만 두고 여기서 재수출한다(기존 import 경로 보존).
EOD_HOUR = 15
EOD_MINUTE = 40

__all__ = [
    "AutotradeStore",
    "EOD_HOUR",
    "EOD_MINUTE",
    "KST",
    "default_run_pipeline",
    "eod_tick",
    "is_after_eod",
    "run_eod",
]


class AutotradeStore:
    """자동매매 활성 스펙·상태 — SettingsStore 2키 래퍼.

    진실 아님: 처리한 거래일은 S3 PaperLedger에서 파생(중복 저장 금지).
    """

    def __init__(self, settings: Any) -> None:
        self._s = settings

    def get_active_spec(self) -> dict[str, Any] | None:
        return self._s.get(_KEY_ACTIVE_SPEC, None)

    def set_active_spec(
        self,
        spec: dict[str, Any],
        *,
        canvas_key: str | None = None,
        at: datetime | None = None,
    ) -> None:
        """활성 스펙을 갈아 끼운다 — 본문이 진실, ``canvas_key``는 **라벨**이다.

        ## 왜 라벨을 스펙 본문 안이 아니라 옆 키에 두는가

        무인 데몬이 실행하는 것은 **활성화 시점에 저장된 이 본문**이다
        (`run_eod`가 읽는 것도 ``get_active_spec()`` 하나뿐이다). 이름을
        본문에 섞으면 언젠가 이름으로 무엇을 실행할지 고르는 코드가 생길
        자리가 열린다 — 그 순간 "검증한 것과 다른 것이 돈다"가 되살아난다.
        옆 키에 두면 판정 경로가 이름을 **볼 수조차 없다**.

        ## 이름과 본문이 갈릴 수 있다

        사용자가 활성화한 뒤 같은 이름의 캔버스를 고치면, 캔버스는 바뀌고
        도는 것은 여기 저장된 사본이다. 그래서 이름만 적지 않고 ``activated_at``
        (사본을 뜬 시각)을 **함께** 적는다. 화면·알림이 "이 이름의 캔버스를
        언제 찍은 사본인가"까지 말할 수 있어야 이름이 거짓말을 하지 않는다.

        키를 주지 않으면 라벨은 **None으로 덮인다**. 옛 라벨이 새 본문 위에
        남는 것이 최악이기 때문이다 — 그때 이름은 아무 관계없는 스펙을 가리킨다.
        """
        # 사용자 명시 활성화 = 재활성 → 트레이딩 중지도 해제(Q1 전진 재개).
        self._s.set(_KEY_ACTIVE_SPEC, spec)
        self._s.set(_KEY_STOPPED, None)
        key = canvas_key.strip() if isinstance(canvas_key, str) else ""
        self._s.set(
            _KEY_ACTIVE_SPEC_LABEL,
            {
                "key": key,
                "activated_at": (at or datetime.now(timezone.utc)).isoformat(),
            }
            if key
            else None,
        )

    def clear_active_spec(self) -> None:
        self._s.set(_KEY_ACTIVE_SPEC, None)
        # 라벨이 본문보다 오래 살면 "없는 스펙의 이름"이 화면에 남는다.
        self._s.set(_KEY_ACTIVE_SPEC_LABEL, None)

    def get_active_spec_label(self) -> dict[str, Any] | None:
        """활성 스펙의 라벨 ``{"key", "activated_at"}`` — 없으면 None.

        None인 경우는 둘이고 **뜻이 같다**: 이 저장소가 캔버스 키를 받기
        전에 활성화된 스펙(마이그레이션 없음), 또는 이름 없는 초안 캔버스.
        둘 다 "이름을 모른다"이지 "스펙이 없다"가 아니다.
        """
        raw = self._s.get(_KEY_ACTIVE_SPEC_LABEL, None)
        if not isinstance(raw, dict):
            return None
        key = raw.get("key")
        if not isinstance(key, str) or not key.strip():
            return None
        at = raw.get("activated_at")
        return {
            "key": key.strip(),
            "activated_at": at if isinstance(at, str) and at else None,
        }

    def get_stopped(self) -> dict[str, Any] | None:
        return self._s.get(_KEY_STOPPED, None)

    def set_stopped(self, reason: str) -> None:
        self._s.set(
            _KEY_STOPPED,
            {"reason": reason, "at": datetime.now(timezone.utc).isoformat()},
        )

    def status(self, ledger: Any) -> dict[str, Any]:
        """파생 뷰 — 가동 중=(활성 스펙 有 ∧ 중지 無). 마지막 처리
        거래일은 S3 원장에서 파생(중복 저장 0)."""
        stopped = self.get_stopped()
        has_spec = self.get_active_spec() is not None
        label = self.get_active_spec_label() if has_spec else None
        last = ledger.last_processed_trade_day()
        return {
            "active": has_spec and stopped is None,
            "stopped": stopped is not None,
            "stopped_reason": stopped["reason"] if stopped else None,
            "last_processed_trade_day": last.isoformat() if last else None,
            "has_active_spec": has_spec,
            # 라벨 — 활성화한 캔버스 이름과 사본을 뜬 시각. **없으면 null**이고
            # 그것은 "이름을 모른다"이지 "스펙이 없다"가 아니다(has_active_spec이
            # 그 답을 따로 갖는다).
            "active_spec_key": label["key"] if label else None,
            "active_spec_activated_at": label["activated_at"] if label else None,
        }


def is_after_eod(now: datetime) -> bool:
    """지금이 그날의 EOD 실행 시각(15:40 KST)을 지났는가.

    기동 catch-up 가드의 판정자 — 오전 재기동이 **미완성 일봉으로** 그날의
    발굴·청산·사이징을 결정하고 거래일을 "처리됨"으로 굳혀 정작 15:40
    실행을 ``already_processed``로 만드는 경로를 막는다 (감사 P0 #3).
    """
    n = to_kst(now)
    return (n.hour, n.minute) >= (EOD_HOUR, EOD_MINUTE)


def run_eod(
    *,
    now: datetime,
    store: AutotradeStore,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    run_pipeline: Any,
) -> str:
    """장마감 자격 판정 + 자격되면 활성 스펙 실행 (ADR 0005 개정 S4).

    순수에 가까운 결정자 — APScheduler·실시간 비의존. cron·기동 catch-up·
    단위 테스트 3곳이 공유. 반환 = 무엇을 했는지 사유 문자열.
    """
    today = to_kst(now).date()
    spec = store.get_active_spec()
    if spec is None:
        _logger.info("EOD 자격 없음 — %s: 활성 스펙 없음", today)
        return "no_active_spec"
    stopped = store.get_stopped()
    if stopped is not None:
        _logger.warning(
            "EOD 무동작 — %s: 자동매매 중지 상태 (사유=%s, 시각=%s). "
            "재활성 전까지 아무것도 하지 않는다.",
            today,
            stopped.get("reason"),
            stopped.get("at"),
        )
        return "stopped"  # Q1: 재활성 전까지 무동작
    if not is_after_eod(now):
        # 기동 catch-up 시각 가드 (감사 P0 #3). **영업일 조회보다 앞에** 둔다 —
        # 오전 재기동이 KIS 영업일 조회를 때리는 것 자체가 "오늘 없음" 응답을
        # 캐시에 굳혀 그날 EOD를 통째로 없애는 경로(감사 3-3)라, 아예 묻지
        # 않는 것이 안전하다. 오늘의 정규 15:40 실행은 그대로 살아 있다.
        _logger.info(
            "EOD 건너뜀 — %s: 아직 EOD 시각(%02d:%02d KST) 전 (now=%s). "
            "미완성 일봉으로 결정하지 않는다; 정규 실행이 담당한다.",
            today,
            EOD_HOUR,
            EOD_MINUTE,
            to_kst(now).strftime("%H:%M"),
        )
        return "before_eod"
    if today not in data_source.get_business_days(today, today):
        _logger.info("EOD 무동작 — %s: 영업일 아님 (KIS 달력)", today)
        return "not_business_day"  # 주말·공휴일 skip (KIS 달력)
    if ledger.is_trade_day_processed(today):
        _logger.info("EOD 무동작 — %s: 이미 처리한 거래일", today)
        return "already_processed"  # S3 멱등·catch-up 통일
    # 묵은 의도 청소 — **판정 전에** 한다. 새 EOD 판정이 나왔다는 것은 옛
    # 의도가 쓰였어야 할 세션이 이미 지났다는 뜻이고, 그것을 살려 두면
    # ``has_open_intent`` dedup이 오늘의 정당한 판정을 막는다.
    ledger.expire_open_intents(today)
    _logger.info(
        "EOD 실행 시작 — %s (노드 %d개)", today, len(spec.get("nodes", []) or [])
    )
    try:
        run_pipeline(
            spec,
            reference_time=today,
            data_source=data_source,
            trade_client=trade_client,
            ledger=ledger,
        )
    except Exception as e:
        # Q1: 시도+raise = 회복 불가(transient는 ADR 0004가 이미 흡수)
        # → 즉시 전역 중지·표면화. 재raise·무한재시도 없음(은폐 금지).
        _logger.exception("EOD 실행 실패 — %s: 자동매매를 중지한다", today)
        store.set_stopped(str(e) or type(e).__name__)
        return "stopped_on_error"
    _logger.info("EOD 실행 완료 — %s", today)
    return "ran"


def default_run_pipeline(
    spec: dict[str, Any],
    *,
    reference_time: Any,
    data_source: Any,
    trade_client: Any,
    ledger: Any,
) -> None:
    """run_eod에 주입되는 실제 실행기 — 저장된 스펙을 기존 노드 엔진으로
    구동(별 데몬·복제 엔진 없음, ADR 0005 §13). 지연 import로 run_eod
    순수성·테스트 비의존 유지.

    ``defer_orders=True``가 이 잡을 **발굴 전용**으로 만든다 — 확정 일봉으로
    판정하되 주문은 내지 않고 원장에 ``pending`` 의도로 적는다. 집행은 익일
    개장 직후 `execute.run_execution`이 맡는다 (ADR 0005 개정 2026-08-18).
    """
    from ..nodes import ExecutionContext, Pipeline, PipelineSpec

    Pipeline(PipelineSpec(**spec)).run(
        ExecutionContext(
            data_source=data_source,
            reference_time=reference_time,
            trade_client=trade_client,
            ledger=ledger,
            defer_orders=True,
        )
    )


def _order_counts(ledger: Any, day: date) -> dict[str, int]:
    """그날 원장에 남은 주문 의도를 상태별로 센다 (없으면 빈 dict).

    관측용이라 **어떤 실패도 삼킨다** — 집계가 트레이딩 틱을 깨선 안 된다.
    """
    fn = getattr(ledger, "orders_for_day", None)
    if fn is None:
        return {}
    try:
        rows = fn(day)
    except Exception:  # noqa: BLE001
        _logger.exception("주문 집계 실패 — %s", day)
        return {}
    counts: dict[str, int] = {}
    for r in rows:
        key = str(r.get("submit_status", "unknown"))
        counts[key] = counts.get(key, 0) + 1
    return counts


def _stale_open_intents(ledger: Any, day: date) -> int:
    """``day`` 이전 의도일의 미집행 의도 수 — 만료 청소량을 재는 자.

    ``orders_for_day``로는 셀 수 없다: 만료 대상은 *지난* 거래일의 행이라
    오늘 집계에 잡히지 않는다. 관측용이라 실패는 삼킨다.
    """
    fn = getattr(ledger, "open_intents", None)
    if fn is None:
        return 0
    try:
        rows = fn()
    except Exception:  # noqa: BLE001
        _logger.exception("미집행 의도 집계 실패 — %s", day)
        return 0
    return sum(1 for r in rows if date.fromisoformat(str(r["trade_date"])) < day)


def eod_tick(
    *,
    settings: Any,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    now: datetime | None = None,
    trigger: str = TRIGGER_CRON,
) -> str:
    """APScheduler cron·기동 catch-up이 호출하는 얇은 셸 — app 자원으로
    run_eod를 조립(동일 함수 3곳 공유) + **결과를 기록·알림으로 표면화**.

    무인 실행이라 이 함수가 남기는 로그·알림이 사후 재구성의 유일한 근거다
    (감사 P0 #6·#7). 반환값은 종전대로 사유 문자열이며, 자격 판정 단계에서
    터진 예외(예: KIS 영업일 조회 장애)도 여기서 잡아 표면화한다 —
    APScheduler가 조용히 삼키는 경로를 없앤다 (감사 2-4).
    """
    moment = now if now is not None else datetime.now(KST)
    day = to_kst(moment).date()
    _logger.info(
        "EOD 틱 시작 — trade_day=%s trigger=%s now=%s",
        day,
        trigger,
        to_kst(moment).isoformat(),
    )
    # 장 시간 밖 발주 금지 가드 — 발굴/발주 분리 후 이 잡은 **주문을 내지
    # 않으므로**(defer_orders=True) 여기서 가드는 *단언*이다: 발동하면 발굴
    # 경로가 계좌에 손댔다는 뜻이고, report가 그것을 경고로 표면화한다.
    # 실제 발주를 막고 여는 자리는 발주 잡(`execute.run_execution`)으로 옮겼다.
    # 가드는 이 틱이 계산한 ``moment``를 본다 — 벽시계를 따로 보면 단언이
    # 무의미해진다(15:40 판정인데 가드는 장중이라 통과시키는 등). 시각 주입
    # 경로는 틱·가드·규칙 엔진이 한 줄기여야 한다.
    guard = (
        OrderWindowGuard(trade_client, now_fn=lambda: moment)
        if trade_client is not None
        else None
    )
    before = _order_counts(ledger, day)
    before_stale = _stale_open_intents(ledger, day)
    error: str | None = None
    try:
        result = run_eod(
            now=moment,
            store=AutotradeStore(settings),
            ledger=ledger,
            data_source=data_source,
            trade_client=guard if guard is not None else trade_client,
            run_pipeline=default_run_pipeline,
        )
    except Exception as e:  # noqa: BLE001 — 자격 판정 단계 예외도 표면화
        _logger.exception("EOD 틱 실패 — trade_day=%s", day)
        result = "tick_failed"
        error = f"{type(e).__name__}: {e}"
    after = _order_counts(ledger, day)
    submitted = after.get("submitted", 0) - before.get("submitted", 0)
    rejected = after.get("rejected", 0) - before.get("rejected", 0)
    # 발굴 잡의 정상 산출물 — 적재한 의도 수. submitted/rejected가 0이 아니면
    # 그건 이 잡이 계좌에 손댔다는 뜻이라 report가 경고로 표면화한다.
    planned = after.get("pending", 0) - before.get("pending", 0)
    expired = max(before_stale - _stale_open_intents(ledger, day), 0)
    if error is None and result in ("stopped_on_error", "stopped"):
        s = AutotradeStore(settings).get_stopped()
        error = s.get("reason") if s else None
    outcome = EodOutcome(
        trade_day=day,
        result=result,
        submitted=max(submitted, 0),
        rejected=max(rejected, 0),
        blocked=tuple(guard.blocked) if guard is not None else (),
        error=error,
        trigger=trigger,
        planned=max(planned, 0),
        expired=expired,
    )
    _logger.info(
        "EOD 틱 종료 — trade_day=%s trigger=%s result=%s planned=%d "
        "expired=%d submitted=%d rejected=%d blocked=%d",
        day,
        trigger,
        result,
        outcome.planned,
        outcome.expired,
        outcome.submitted,
        outcome.rejected,
        len(outcome.blocked),
    )
    notify_eod(settings, outcome)
    # 조종석 — 텔레그램과 **같은 판정**(should_notify)으로 알림을 남기고,
    # 실제로 실행한 틱(result="ran")에서만 스냅샷을 갱신한다. 무동작 틱까지
    # 갱신하면 기동 catch-up이 곧 KIS 호출이 된다(자동 조회 금지).
    from ..cockpit.hooks import after_tick
    from .report import format_report, should_notify

    after_tick(
        settings,
        outcome,
        message=format_report(outcome),
        notable=should_notify(outcome),
        trade_client=trade_client,
        data_source=data_source,
        now=moment,
    )
    return result
