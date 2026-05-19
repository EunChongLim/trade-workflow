"""자동매매 API — 활성 스펙 활성화/해제·상태 (ADR 0005 개정 S4).

S4 = 토대(저장+스케줄러+상태+최소 API). S5가 캔버스 UI·잔고/체결을
이 위에 얹는다. S6가 S5 없이 헤드리스 가동 가능하도록 활성화 경로는
여기(API)가 소유. PUT 경계검증: Trade(mode=실테스트) 노드 ≥1개.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..autotrade.scheduler import AutotradeStore
from ..dependencies import get_ledger, get_settings, get_trade_client
from ..nodes import PipelineSpec
from ..settings import SettingsStore

router = APIRouter()


def _has_paper_trade_node(spec: PipelineSpec) -> bool:
    return any(
        n.type == "trade" and (n.params or {}).get("mode") == "실테스트"
        for n in spec.nodes
    )


@router.get("/autotrade/active-spec")
def get_active_spec(
    settings: SettingsStore = Depends(get_settings),
) -> dict | None:
    return AutotradeStore(settings).get_active_spec()


@router.get("/autotrade/recent-orders")
def get_recent_orders(
    limit: int = 20,
    ledger=Depends(get_ledger),
) -> dict:
    return {"items": ledger.recent_orders(limit)}


@router.get("/autotrade/recent-fills")
def get_recent_fills(
    limit: int = 20,
    trade_client=Depends(get_trade_client),
) -> dict:
    if trade_client is None:
        return {"kis_connected": False, "items": []}
    return {"kis_connected": True, "items": trade_client.recent_fills(limit)}


@router.get("/autotrade/paper-balance")
def get_paper_balance(
    trade_client=Depends(get_trade_client),
) -> dict:
    if trade_client is None:
        return {"kis_connected": False, "items": []}
    return {"kis_connected": True, "items": trade_client.inquire_balance()}


@router.get("/autotrade/status")
def get_status(
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    return AutotradeStore(settings).status(ledger)


@router.delete("/autotrade/active-spec")
def delete_active_spec(
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    store = AutotradeStore(settings)
    store.clear_active_spec()
    return store.status(ledger)


@router.put("/autotrade/active-spec")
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
    store = AutotradeStore(settings)
    store.set_active_spec(spec.model_dump(mode="json"))
    return store.status(ledger)
