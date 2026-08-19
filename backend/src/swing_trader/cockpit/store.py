"""조종석 스냅샷·알림 영속 — 전역 SettingsStore 2키 (새 메커니즘 0).

``AutotradeStore``가 활성 스펙·중지 플래그를 같은 저장소 2키로 담는 것과
같은 형태다. 조종석은 **거래 평면**이라 소유자 1벌이면 되고(ADR 0012),
전역 ``.cache/settings.json``이 이미 그 소유권·수명을 갖는다 — 사용자별
저장소로 쪼개면 "누구의 계좌인가"가 거짓이 된다(계좌는 하나다).

무인 잡(`eod_tick`·`execution_tick`)이 손에 쥔 것도 이 ``settings``라,
스냅샷 갱신을 잡에 얹는 데 새 배선이 필요 없다는 점도 같은 선택의 결과다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

_logger = logging.getLogger(__name__)

KEY_SNAPSHOT = "cockpit_snapshot"
KEY_ALERTS = "cockpit_alerts"
# 날짜별 총평가금액 이력 — **전일 기준 손익의 유일한 출처**. 아래 참조.
KEY_EQUITY_DAILY = "cockpit_equity_daily"

# 최근 알림 보관 상한. 조종석은 "지금 무슨 일인가"를 보는 자리라 긴 역사는
# 원장·로그의 몫이다. 설정 JSON 한 파일에 사는 값이라 크기도 묶어 둔다.
MAX_ALERTS = 50

LEVELS = ("info", "warn", "error")

# 자산 이력 보관 일수. 전일 대비 하나만 쓰지만 **하루치만 두면 주말·휴장·
# 앱을 며칠 안 연 구간에서 기준선이 통째로 사라진다**. 40일이면 연휴를 다
# 덮고 설정 JSON 한 파일에 사는 값이라 크기도 무해하다.
MAX_EQUITY_DAYS = 40


class CockpitStore:
    """스냅샷 1벌 + 최근 알림 링버퍼."""

    def __init__(self, settings: Any) -> None:
        self._s = settings

    # ── 스냅샷 ────────────────────────────────────────────────────────────

    def get_snapshot(self) -> dict[str, Any] | None:
        """저장된 스냅샷(없으면 None). **None은 "아직 조회한 적 없음"이다** —
        빈 스냅샷과 뜻이 다르므로 호출자가 뭉개지 않도록 그대로 돌려준다."""
        snap = self._s.get(KEY_SNAPSHOT, None)
        return snap if isinstance(snap, dict) else None

    def save_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._s.set(KEY_SNAPSHOT, snapshot)

    # ── 전일 기준 자산 (손익 보고의 기준선) ───────────────────────────────
    #
    # ``account.pnl_today``가 계약에서 **항상 null**이었던 이유는 하나다:
    # 전일 기준 자산이 로컬에도 KIS 잔고 응답에도 없다. KIS가 돌려주는 것은
    # *지금* 예수금·총평가금액 둘뿐이고, "어제 얼마였나"를 묻는 API는 이
    # 클라이언트에 없다.
    #
    # 그래서 **우리가 매일 남긴다.** 계좌를 볼 때마다(무인 잡·[지금 조회])
    # 그날의 총평가금액을 한 줄 적어 두면, 다음 날의 손익은 뺄셈 하나다.
    # 새 저장 메커니즘이 아니라 이 저장소의 세 번째 키일 뿐이다 —
    # 스냅샷·알림과 같은 파일, 같은 소유권, 같은 수명.
    #
    # 기준선이 아직 없는 날(오늘 처음 켠 계좌)은 여전히 **null**이다.
    # 0으로 채우면 "오늘 변동 없음"이라는 거짓말이 된다.

    def record_equity(self, day: date, equity: float) -> None:
        """그날의 총평가금액을 적는다 (같은 날 재조회면 마지막 값이 이긴다)."""
        rows = [r for r in self._equity_rows() if r["date"] != day.isoformat()]
        rows.insert(0, {"date": day.isoformat(), "equity": float(equity)})
        rows.sort(key=lambda r: r["date"], reverse=True)
        self._s.set(KEY_EQUITY_DAILY, rows[:MAX_EQUITY_DAYS])

    def equity_baseline(self, before: date) -> tuple[date, float] | None:
        """``before`` **이전**의 가장 최근 총평가금액 — 없으면 None(모른다)."""
        for row in self._equity_rows():
            if row["date"] < before.isoformat():
                return date.fromisoformat(row["date"]), float(row["equity"])
        return None

    def _equity_rows(self) -> list[dict[str, Any]]:
        raw = self._s.get(KEY_EQUITY_DAILY, None)
        if not isinstance(raw, list):
            return []
        rows = []
        for r in raw:
            if not isinstance(r, dict):
                continue
            try:
                rows.append({"date": str(r["date"]), "equity": float(r["equity"])})
            except (KeyError, TypeError, ValueError):
                continue
        rows.sort(key=lambda r: r["date"], reverse=True)
        return rows

    # ── 알림 ──────────────────────────────────────────────────────────────

    def alerts(self, limit: int = 20) -> list[dict[str, Any]]:
        """최근 알림 (새 것부터). 저장된 값이 깨져 있으면 빈 목록."""
        raw = self._s.get(KEY_ALERTS, None)
        if not isinstance(raw, list):
            return []
        items = [a for a in raw if isinstance(a, dict)]
        return items[: max(limit, 0)]

    def add_alert(
        self, level: str, message: str, *, at: datetime | None = None
    ) -> dict[str, Any]:
        """알림 1건 적재 (새 것이 앞). 절대 raise하지 않는 호출부에서 쓰이므로
        여기서도 조용히 실패하지 않게 예외는 호출자에게 맡긴다 — 대신
        ``record_alert``가 감싸는 자리다."""
        entry = {
            "level": level if level in LEVELS else "info",
            "at": (at or datetime.now(timezone.utc)).astimezone().isoformat(),
            "message": message,
        }
        existing = self.alerts(MAX_ALERTS)
        self._s.set(KEY_ALERTS, [entry, *existing][:MAX_ALERTS])
        return entry


def record_alert(
    settings: Any, level: str, message: str, *, at: datetime | None = None
) -> bool:
    """알림 적재를 **절대 실패하지 않는** 형태로 감싼다.

    부르는 자리가 무인 트레이딩 틱이다 — 관측 장치가 트레이딩을 깨뜨리는 것은
    본말전도라, 이 저장소의 다른 관측 코드(`_order_counts` 등)와 같은 규칙을 쓴다.
    """
    try:
        CockpitStore(settings).add_alert(level, message, at=at)
        return True
    except Exception:  # noqa: BLE001 — 알림 적재 실패가 틱을 깨선 안 된다
        _logger.exception("조종석 알림 적재 실패 — level=%s", level)
        return False
