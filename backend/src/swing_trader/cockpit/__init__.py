"""조종석(Daily Cockpit) 읽기 모델 — 첫 화면이 보는 "오늘의 상황판".

이 패키지의 존재 이유는 **읽기와 조회를 갈라 놓는 것** 하나다.

상황판이 첫 화면이 되면, 순진하게 만든 읽기 모델은 앱을 열 때마다 KIS
잔고 조회를 낸다. 이 저장소는 그 형태를 이미 한 번 걷어냈다(모달 열 때
나가던 자동 조회 제거). 무거운 작업은 **명시적 실행 + 결과 캐시**라는
것이 기록된 선호다. 그래서 여기서는:

- ``GET /cockpit/today``  → 저장된 **스냅샷**을 읽는다. KIS 호출 0.
- ``POST /cockpit/refresh`` → 사용자가 [지금 조회]를 눌렀을 때만 KIS를 본다.
- 무인 잡(발굴 15:40 / 발주 09:05)이 **실제로 계좌를 본 날**에는 스냅샷이
  덤으로 갱신된다 — 어차피 그때 잔고를 조회하기 때문이다.

그리고 **"실패"와 "없음"과 "아직 안 봄"을 절대 뭉개지 않는다** — 섹션마다
자기 ``status``를 갖고, 빈 목록(없음)·``error``(모름)·``unknown``(아직
조회한 적 없음)이 구조적으로 갈린다. 전수 테스트 F-5/F-12/F-13이 전부 이
구분이 없어서 생긴 결함이었다.
"""

from .read_model import (
    STATUS_ERROR,
    STATUS_OK,
    STATUS_UNKNOWN,
    build_snapshot,
    build_today,
)
from .store import CockpitStore

__all__ = [
    "STATUS_ERROR",
    "STATUS_OK",
    "STATUS_UNKNOWN",
    "CockpitStore",
    "build_snapshot",
    "build_today",
]
