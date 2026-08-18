"""자동매매 API — 활성 스펙 활성화/해제·상태 (ADR 0005 개정 S4).

S4 = 토대(저장+스케줄러+상태+최소 API). S5가 캔버스 UI·잔고/체결을
이 위에 얹는다. S6가 S5 없이 헤드리스 가동 가능하도록 활성화 경로는
여기(API)가 소유. PUT 경계검증: Trade(mode=실테스트) 노드 ≥1개.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..autotrade.scheduler import AutotradeStore
from ..dependencies import get_ledger, get_settings, get_trade_client, require_owner
from ..nodes import PipelineSpec
from ..settings import SettingsStore

# 자동매매는 **거래 평면**이다 — 소유자의 KIS 모의계좌에 무인으로 주문을 내는
# 스펙을 갈아 끼우고 데몬을 멈추는 자리 (PRD "거래 평면 = 소유자 전용",
# 이슈 15 A항). 두 겹으로 막는다:
#   1. `accounts/gate.py`의 `OWNER_ONLY_PATH_PREFIXES` — 경로 기반 바깥 겹
#   2. 여기 라우터 레벨 `require_owner` — **경로가 바뀌어도 따라오는** 진짜 판정
# 라우터를 하나 더 두는 이유가 그 이중성이다. 새 자동매매 라우트는
# `owner_router`에 달기만 하면 자동으로 잠긴다 (`router`에 달면 뚫린다 —
# tests/api/test_trading_plane_owner_only.py가 전수로 막는다).
owner_router = APIRouter(dependencies=[Depends(require_owner)])
router = APIRouter()


def _has_paper_trade_node(spec: PipelineSpec) -> bool:
    return any(
        n.type == "trade" and (n.params or {}).get("mode") == "실테스트"
        for n in spec.nodes
    )


def _reject_bypassed_nodes(spec: PipelineSpec) -> None:
    """우회(bypass) 노드가 하나라도 있으면 활성 스펙이 될 수 없다.

    우회는 "이 층을 빼면 어떻게 되나"를 재는 **실험용 장치**다(이슈 07).
    실험 스펙이 무인 데몬에 그대로 실리면 사용자가 의도하지 않은 규칙으로
    주문이 나간다 — 모의 하드가드(ADR 0006)와 같은 자리의 차단기.
    """
    bypassed = [n for n in spec.nodes if n.disabled]
    if bypassed:
        listed = ", ".join(f"{n.id}({n.type})" for n in bypassed)
        raise HTTPException(
            status_code=422,
            detail=(
                f"우회(bypass) 상태 노드가 있어 활성 스펙으로 배포할 수 "
                f"없습니다: {listed}. 실험용 스펙의 무인 데몬 활성화를 "
                "차단합니다 — 우회를 해제한 뒤 다시 활성화하세요."
            ),
        )


@owner_router.get("/autotrade/active-spec")
def get_active_spec(
    settings: SettingsStore = Depends(get_settings),
) -> dict | None:
    return AutotradeStore(settings).get_active_spec()


@owner_router.get("/autotrade/recent-orders")
def get_recent_orders(
    limit: int = 20,
    ledger=Depends(get_ledger),
) -> dict:
    return {"items": ledger.recent_orders(limit)}


@owner_router.get("/autotrade/recent-fills")
def get_recent_fills(
    limit: int = 20,
    trade_client=Depends(get_trade_client),
) -> dict:
    if trade_client is None:
        return {"kis_connected": False, "items": []}
    return {"kis_connected": True, "items": trade_client.recent_fills(limit)}


@owner_router.get("/autotrade/paper-balance")
def get_paper_balance(
    trade_client=Depends(get_trade_client),
) -> dict:
    if trade_client is None:
        return {"kis_connected": False, "items": []}
    return {"kis_connected": True, "items": trade_client.inquire_balance()}


@owner_router.get("/autotrade/status")
def get_status(
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    return AutotradeStore(settings).status(ledger)


@owner_router.delete("/autotrade/active-spec")
def delete_active_spec(
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    store = AutotradeStore(settings)
    store.clear_active_spec()
    return store.status(ledger)


@owner_router.put("/autotrade/active-spec")
def put_active_spec(
    spec: PipelineSpec,
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    if not _has_paper_trade_node(spec):
        raise HTTPException(
            status_code=422,
            detail=(
                "활성 스펙은 Trade(mode=실테스트) 노드를 최소 1개 "
                "포함해야 합니다 (백테스트/실운영 스펙 무인 활성화 차단)."
            ),
        )
    _reject_bypassed_nodes(spec)
    store = AutotradeStore(settings)
    store.set_active_spec(spec.model_dump(mode="json"))
    return store.status(ledger)


router.include_router(owner_router)
