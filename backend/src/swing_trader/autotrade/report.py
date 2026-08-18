"""무인 EOD 실행 결과 알림 (감사 P0 #6 — "조용한 실패"를 깬다).

전송 경로는 **기존 텔레그램 노드의 것을 그대로 재사용**한다
(`nodes/library/notify.send_telegram_message`, ``TELEGRAM_BOT_TOKEN``) —
새 알림 인프라 0. 토큰 미설정이면 그 함수가 경고 로깅 후 False를 돌려주고
호출자는 계속 간다(노드와 동일한 fault-tolerance).

**chat_id 출처 = 전역 SettingsStore(소유자 평면) 우선, env 폴백.**
- 활성 스펙에서 뽑지 않는다: 스펙은 *전략*이지 *운영 채널*이 아니고,
  telegram_notify 노드가 없는 스펙도 정상이며, 스펙을 갈아끼울 때마다
  운영 알림이 끊기는 것은 사고다.
- 전역 `.cache/settings.json`은 활성 스펙·트레이딩 중지가 이미 사는 곳이고
  거래 평면은 소유자 전용(이슈 15 D항)이라 소유권·수명이 정확히 맞는다.
- 설정 UI가 아직 없어 그 키를 넣을 화면이 없으므로, 봇 토큰과 같은
  `backend/.env`에서 한 번에 끝낼 수 있도록 ``TELEGRAM_NOTIFY_CHAT_ID``
  폴백을 둔다. 설정 키가 있으면 그쪽이 항상 이긴다.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Any

_logger = logging.getLogger(__name__)

SETTING_KEY_CHAT_ID = "autotrade_notify_chat_id"
ENV_CHAT_ID = "TELEGRAM_NOTIFY_CHAT_ID"

# 이 결과들은 무조건 알린다 — 실행했거나 실패했거나.
ALWAYS_NOTIFY = frozenset({"ran", "stopped_on_error", "tick_failed"})

# 상태 지속 경보 — **정규 실행(cron)에서만** 알린다. 중지 상태는 사용자
# 조치가 필요하니 하루 1회 상기시킬 값어치가 있지만, 기동 catch-up까지
# 울리면 재기동마다 같은 문구가 반복돼 정작 사고 알림이 묻힌다.
RECURRING_NOTIFY = frozenset({"stopped"})

# 나머지(no_active_spec·not_business_day·already_processed·before_eod)는
# **정상적인 무동작**이라 로그만 남긴다.

# 기동 catch-up 트리거 이름 — main.py가 넘기는 값과 한 벌.
TRIGGER_CRON = "cron"

_RESULT_LABEL = {
    "ran": "실행함",
    "stopped_on_error": "실패 → 자동매매 중지",
    "tick_failed": "실패 (실행 자격 판정 단계)",
    "stopped": "무동작 — 자동매매가 중지 상태입니다 (재활성 필요)",
    "no_active_spec": "무동작 — 활성 스펙 없음",
    "not_business_day": "무동작 — 영업일 아님",
    "already_processed": "무동작 — 이미 처리한 거래일",
    "before_eod": "건너뜀 — EOD 시각 전",
}


@dataclass(frozen=True)
class EodOutcome:
    """무인 EOD 틱 1회의 결과 요약 — 로그·알림이 공유하는 값."""

    trade_day: date
    result: str
    submitted: int = 0
    rejected: int = 0
    blocked: tuple[str, ...] = field(default_factory=tuple)
    error: str | None = None
    trigger: str = TRIGGER_CRON

    @property
    def order_attempts(self) -> int:
        return self.submitted + self.rejected


def should_notify(outcome: EodOutcome) -> bool:
    """알릴 가치가 있는가 — 실패·거부·차단은 언제나 알린다."""
    if outcome.result in ALWAYS_NOTIFY:
        return True
    if outcome.result in RECURRING_NOTIFY and outcome.trigger == TRIGGER_CRON:
        return True
    return outcome.rejected > 0 or bool(outcome.blocked)


def resolve_chat_id(settings: Any) -> str | None:
    """알림 대상 chat_id — 전역 설정 우선, ``TELEGRAM_NOTIFY_CHAT_ID`` 폴백."""
    raw = None
    if settings is not None:
        try:
            raw = settings.get(SETTING_KEY_CHAT_ID, None)
        except Exception:  # noqa: BLE001 — 알림이 트레이딩 틱을 깨선 안 된다
            _logger.exception("알림 chat_id 설정 조회 실패")
            raw = None
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return os.environ.get(ENV_CHAT_ID, "").strip() or None


def format_report(outcome: EodOutcome) -> str:
    label = _RESULT_LABEL.get(outcome.result, outcome.result)
    lines = [
        f"[자동매매] {outcome.trade_day.isoformat()} EOD — {label}",
    ]
    if outcome.order_attempts:
        lines.append(
            f"주문 시도 {outcome.order_attempts}건 "
            f"(제출 {outcome.submitted} · 거부 {outcome.rejected})"
        )
    elif outcome.result == "ran":
        lines.append("주문 시도 0건")
    if outcome.blocked:
        lines.append(
            f"⚠️ 장 시간 밖이라 발주 {len(outcome.blocked)}건을 차단했습니다 "
            "— EOD 시각(15:40)이 정규장 마감(15:30) 이후라 시장가 주문이 "
            "나갈 수 없습니다."
        )
        lines.extend(f"  · {b}" for b in outcome.blocked)
    if outcome.error:
        lines.append(f"사유: {outcome.error}")
    return "\n".join(lines)


def notify_eod(settings: Any, outcome: EodOutcome) -> bool:
    """결과를 텔레그램으로 1건 발송 — 전송했으면 True.

    **절대 raise하지 않는다.** 알림 실패가 자동매매 틱을 깨뜨리는 것은
    본말전도다. 미설정·실패는 로그에만 남긴다.
    """
    if not should_notify(outcome):
        return False
    chat_id = resolve_chat_id(settings)
    if not chat_id:
        _logger.warning(
            "EOD 결과 알림 생략 — 대상 chat_id 미설정 "
            "(설정 키 %s 또는 환경변수 %s). result=%s",
            SETTING_KEY_CHAT_ID,
            ENV_CHAT_ID,
            outcome.result,
        )
        return False
    try:
        from ..nodes.library.notify import send_telegram_message

        return send_telegram_message(chat_id, format_report(outcome))
    except Exception:  # noqa: BLE001 — 알림 경로 어떤 실패도 틱을 깨지 않는다
        _logger.exception("EOD 결과 알림 전송 실패 — result=%s", outcome.result)
        return False
