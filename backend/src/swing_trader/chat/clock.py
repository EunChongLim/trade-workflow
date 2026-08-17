"""MonotonicClock — 식별자용 단조 증가 시각 (.scratch/product-benchmark/issues/10).

Windows의 시계 해상도에서는 ``datetime.now(timezone.utc)``가 연속 호출에 **같은
값**을 돌려준다(이 저장소 실측: 8회 연속 호출 전부 동일). 그래서 타임스탬프만으로
만든 대화 id가 같은 틱에서 충돌해 서로 다른 대화가 한 디렉토리를 공유했고,
로그 항목의 ``at``도 동률이 나 목록 정렬(updated_at desc)이 뒤집혔다.

여기서는 벽시계를 읽되 **직전 반환값보다 항상 큰** 시각을 낸다(동률이면 1µs 전진).
- 고유성: 같은 프로세스 안에서 두 번 같은 값이 나오지 않는다.
- 정렬: 반환값이 단조 증가라 ``%Y%m%dT%H%M%S%f``(고정폭) 문자열의 사전식 정렬 =
  시간순이라는 기존 성질이 그대로 보존된다 — 대화 목록·스냅샷 glob 정렬이 의존.
- 시계 역행(NTP 보정)에도 id 순서가 뒤집히지 않는다.

프로세스 **간** 충돌은 이 시계가 막지 못한다 — 대화 id는 랜덤 접미로 보강한다
(session.py ``_new_conversation_id``).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

STAMP_FORMAT = "%Y%m%dT%H%M%S%f"  # Windows 파일명 호환 — 콜론 없음


def _wall_now() -> datetime:
    return datetime.now(timezone.utc)


class MonotonicClock:
    """직전 반환값보다 항상 큰 UTC 시각을 내는 시계. 스레드 안전."""

    def __init__(self, wall: Callable[[], datetime] | None = None) -> None:
        self._wall = wall or _wall_now
        self._lock = threading.Lock()
        self._last: datetime | None = None

    def now(self) -> datetime:
        with self._lock:
            t = self._wall()
            if self._last is not None and t <= self._last:
                t = self._last + timedelta(microseconds=1)
            self._last = t
            return t

    def stamp(self) -> str:
        """파일명·id용 문자열 시각 — 고정폭이라 사전식 정렬 = 시간순."""
        return self.now().strftime(STAMP_FORMAT)


_CLOCK = MonotonicClock()  # 프로세스 공용 (테스트는 monkeypatch로 교체)


def monotonic_now() -> datetime:
    return _CLOCK.now()


def stamp() -> str:
    return _CLOCK.stamp()
