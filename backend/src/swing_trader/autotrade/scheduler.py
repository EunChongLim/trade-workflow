"""S4 EOD 스케줄러 — 무인 자동매매 (ADR 0005 개정 2026-05-20 S4).

``AutotradeStore``: 자동매매 활성 스펙·트레이딩 중지 상태를 기존
SettingsStore 2키로 영속(새 메커니즘 0). ``run_eod``: 장마감 자격 판정
+ 활성 스펙 실행 — APScheduler·실시간 비의존 순수 함수(cron·기동
catch-up·단위 테스트 3곳 공유).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

_KEY_ACTIVE_SPEC = "active_autotrade_spec"
_KEY_STOPPED = "autotrade_stopped"

# KSE 정규장 15:30 마감 + 일봉 확정 버퍼. 사용자 튜너블 아님(내부
# 운영값) — 상수로 둔다(ADR 0005 개정 S4). TZ=Asia/Seoul(stdlib).
KST = ZoneInfo("Asia/Seoul")
EOD_HOUR = 15
EOD_MINUTE = 40


class AutotradeStore:
    """자동매매 활성 스펙·상태 — SettingsStore 2키 래퍼.

    진실 아님: 처리한 거래일은 S3 PaperLedger에서 파생(중복 저장 금지).
    """

    def __init__(self, settings: Any) -> None:
        self._s = settings

    def get_active_spec(self) -> dict[str, Any] | None:
        return self._s.get(_KEY_ACTIVE_SPEC, None)

    def set_active_spec(self, spec: dict[str, Any]) -> None:
        # 사용자 명시 활성화 = 재활성 → 트레이딩 중지도 해제(Q1 전진 재개).
        self._s.set(_KEY_ACTIVE_SPEC, spec)
        self._s.set(_KEY_STOPPED, None)

    def clear_active_spec(self) -> None:
        self._s.set(_KEY_ACTIVE_SPEC, None)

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
        last = ledger.last_processed_trade_day()
        return {
            "active": has_spec and stopped is None,
            "stopped": stopped is not None,
            "stopped_reason": stopped["reason"] if stopped else None,
            "last_processed_trade_day": last.isoformat() if last else None,
            "has_active_spec": has_spec,
        }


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
    spec = store.get_active_spec()
    if spec is None:
        return "no_active_spec"
    if store.get_stopped() is not None:
        return "stopped"  # Q1: 재활성 전까지 무동작
    today = now.date()
    if today not in data_source.get_business_days(today, today):
        return "not_business_day"  # 주말·공휴일 skip (KIS 달력)
    if ledger.is_trade_day_processed(today):
        return "already_processed"  # S3 멱등·catch-up 통일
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
        store.set_stopped(str(e) or type(e).__name__)
        return "stopped_on_error"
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
    순수성·테스트 비의존 유지."""
    from ..nodes import ExecutionContext, Pipeline, PipelineSpec

    Pipeline(PipelineSpec(**spec)).run(
        ExecutionContext(
            data_source=data_source,
            reference_time=reference_time,
            trade_client=trade_client,
            ledger=ledger,
        )
    )


def eod_tick(
    *,
    settings: Any,
    ledger: Any,
    data_source: Any,
    trade_client: Any,
    now: datetime | None = None,
) -> str:
    """APScheduler cron·기동 catch-up이 호출하는 얇은 셸 — app 자원으로
    run_eod를 조립(동일 함수 3곳 공유)."""
    return run_eod(
        now=now if now is not None else datetime.now(KST),
        store=AutotradeStore(settings),
        ledger=ledger,
        data_source=data_source,
        trade_client=trade_client,
        run_pipeline=default_run_pipeline,
    )
