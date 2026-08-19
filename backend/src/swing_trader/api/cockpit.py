"""조종석 API — 첫 화면이 읽는 "오늘의 상황판" (PRD `.scratch/daily-cockpit`).

**두 라우트의 차이가 이 모듈의 전부다.**

- ``GET /cockpit/today``   — 저장된 스냅샷 + 로컬 원장/설정. **KIS 호출 0.**
- ``POST /cockpit/refresh`` — 사용자가 [지금 조회]를 눌렀을 때. 여기서만 KIS.

상황판이 첫 화면이라 GET이 KIS를 때리면 **앱을 열 때마다** 잔고 조회가 나간다.
이 저장소는 그 형태를 이미 한 번 걷어냈고(모달 열 때의 자동 조회 제거), 무거운
작업은 명시적 실행 + 결과 캐시라는 것이 기록된 선호다. 두 라우트를 가른 이유가
그것이고, 응답의 ``as_of``가 "언제 값인지"를 숨기지 않는 대가다.

거래 평면이라 **소유자 전용**이다(ADR 0012). 자동매매 라우터와 같은 두 겹:
경로 접두사(`accounts/gate.py`의 ``OWNER_ONLY_PATH_PREFIXES``) + 라우터 레벨
``require_owner``. 새 조종석 라우트는 ``owner_router``에 달기만 하면 잠긴다.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request

from ..autotrade.order_window import KST
from ..autotrade.scheduler import AutotradeStore
from ..cockpit import CockpitStore, build_today
from ..cockpit.hooks import refresh_snapshot
from ..dependencies import (
    get_data_source,
    get_ledger,
    get_settings,
    get_trade_client,
    require_owner,
)
from ..settings import SettingsStore

owner_router = APIRouter(dependencies=[Depends(require_owner)])
router = APIRouter()


def _scheduler_running(request: Request) -> bool:
    """무인 잡이 실제로 떠 있는가 — "가동 중"이라는 말의 전제.

    스케줄러는 명시 옵트인이라(``SWING_TRADER_SCHEDULER``) 개발 서버에서는
    떠 있지 않다. 그 상태에서 "running"이라고 그리면 화면이 거짓말을 한다.
    """
    return getattr(request.app.state, "scheduler", None) is not None


@owner_router.get("/cockpit/today")
def get_today(
    request: Request,
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    """오늘의 상황판 — **읽기 전용, KIS 호출 0.**

    스냅샷이 아예 없으면 빈 값이 아니라 ``status="never_refreshed"``와 섹션
    ``status="unknown"``으로 "아직 조회한 적 없음"을 말한다.
    """
    return build_today(
        now=datetime.now(KST),
        snapshot=CockpitStore(settings).get_snapshot(),
        autotrade_store=AutotradeStore(settings),
        ledger=ledger,
        cockpit_store=CockpitStore(settings),
        scheduler_running=_scheduler_running(request),
    )


@owner_router.post("/cockpit/refresh")
def refresh(
    request: Request,
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
    trade_client=Depends(get_trade_client),
    data_source=Depends(get_data_source),
) -> dict:
    """계좌를 **지금** 한 번 읽어 스냅샷을 갈아 끼우고, 상황판을 돌려준다.

    주문을 내지 않는다 — 잔고·시세·지수 조회뿐이다(읽기 전용). 조회가 실패한
    섹션은 스냅샷에 ``error``로 남는다: 실패를 지우고 옛 값을 남겨 두면 화면이
    낡은 값을 지금 값처럼 보여 준다.
    """
    now = datetime.now(KST)
    store = CockpitStore(settings)
    autotrade_store = AutotradeStore(settings)
    # 무인 잡과 **같은 함수**를 쓴다 — 조회 경로가 둘이면 전일 기준선이
    # "누가 계좌를 봤느냐"에 따라 생겼다 말았다 한다(손익 보고가 그 위에 선다).
    snapshot = refresh_snapshot(
        settings, trade_client=trade_client, data_source=data_source, now=now
    ) or store.get_snapshot()
    return build_today(
        now=now,
        snapshot=snapshot,
        autotrade_store=autotrade_store,
        ledger=ledger,
        cockpit_store=store,
        scheduler_running=_scheduler_running(request),
    )


router.include_router(owner_router)
