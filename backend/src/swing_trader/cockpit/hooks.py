"""무인 잡 → 조종석 연결부 — **틱이 계좌를 본 김에** 스냅샷을 갱신한다.

상황판이 첫 화면이라 조회는 명시적이어야 하고(자동 트리거 금지), 그래서
사용자가 [지금 조회]를 누르지 않으면 값이 낡는다. 그 낡음을 메우는 자리가
여기다: 발굴 15:40 · 발주 09:05 잡은 **어차피 잔고를 조회한다**. 그 직후에
스냅샷을 한 번 찍어 두면 새 KIS 호출은 아침·저녁 각 1회뿐이고, 사용자는
앱을 열자마자 그날 값을 본다.

**조건은 ``result == "ran"``이다.** 무동작으로 끝난 틱(활성 스펙 없음·주말·
EOD 시각 전·기동 catch-up)은 계좌를 보지 않았다 — 거기서 스냅샷을 찍으면
"앱을 띄우면 KIS 호출이 딸려 온다"가 스케줄러 쪽에서 되살아난다.

이 모듈의 함수는 **절대 raise하지 않는다.** 관측 장치가 트레이딩 틱을
깨뜨리는 것은 본말전도이며, 저장소의 다른 관측 코드(`_order_counts` 등)와
같은 규칙이다.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from .store import CockpitStore, record_alert

_logger = logging.getLogger(__name__)

# 무동작·건너뜀은 조종석 알림에 남기지 않는다 — 알림 판정은 텔레그램과 **같은
# 함수**(report.should_notify / should_notify_execution)를 쓴다. 두 곳이 서로
# 다른 기준으로 울리면 "텔레그램엔 왔는데 화면엔 없다"가 생긴다.
_ERROR_RESULTS = frozenset({"stopped_on_error", "tick_failed", "no_trade_client"})
_WARN_RESULTS = frozenset({"stopped"})


def alert_level(outcome: Any) -> str:
    """틱 결과의 심각도 — error(조치 필요) · warn(주의) · info(정상 실행)."""
    if outcome.result in _ERROR_RESULTS or outcome.error:
        return "error"
    if outcome.result in _WARN_RESULTS:
        return "warn"
    if getattr(outcome, "rejected", 0) or getattr(outcome, "blocked", ()):
        return "warn"
    if getattr(outcome, "expired", 0) or getattr(outcome, "skipped", 0):
        return "warn"
    return "info"


def refresh_snapshot(
    settings: Any,
    *,
    trade_client: Any,
    data_source: Any,
    now: datetime,
) -> bool:
    """스냅샷을 지금 값으로 갈아 끼운다. 성공하면 True (실패해도 raise 없음)."""
    try:
        from ..autotrade.scheduler import AutotradeStore
        from .read_model import build_snapshot

        snapshot = build_snapshot(
            now=now,
            trade_client=trade_client,
            data_source=data_source,
            active_spec=AutotradeStore(settings).get_active_spec(),
        )
        CockpitStore(settings).save_snapshot(snapshot)
        return True
    except Exception:  # noqa: BLE001 — 조종석 갱신 실패가 트레이딩을 깨선 안 된다
        _logger.exception("조종석 스냅샷 갱신 실패")
        return False


def after_tick(
    settings: Any,
    outcome: Any,
    *,
    message: str,
    notable: bool,
    trade_client: Any = None,
    data_source: Any = None,
    now: datetime,
) -> None:
    """틱 1회의 뒷정리 — 알릴 값어치가 있으면 알림 적재, 실행했으면 스냅샷 갱신."""
    if notable:
        record_alert(settings, alert_level(outcome), message)
    if outcome.result == "ran":
        refresh_snapshot(
            settings, trade_client=trade_client, data_source=data_source, now=now
        )
