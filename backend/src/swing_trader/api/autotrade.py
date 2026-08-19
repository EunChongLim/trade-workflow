"""자동매매 API — 활성 스펙 활성화/해제·상태 (ADR 0005 개정 S4).

S4 = 토대(저장+스케줄러+상태+최소 API). S5가 캔버스 UI·잔고/체결을
이 위에 얹는다. S6가 S5 없이 헤드리스 가동 가능하도록 활성화 경로는
여기(API)가 소유.

PUT 경계검증 네 겹 — 전부 "무인 데몬이 사용자가 검증한 것과 다르게 도는" 것을
막는 자리다:
  1. Trade(mode=실테스트) 노드 ≥1개  (백테스트/실운영 스펙 활성화 차단)
  2. 우회(bypass) 노드 0             (실험 스펙 활성화 차단, 이슈 07)
  3. 실행되지 않는 역할 배선 0       (타점·퇴출·청산 포트 = 조용히 무시됨)
  4. 실테스트 Trade 파라미터 계약     (청산 규칙 ≥1개 — 절대 팔지 않는 봇 차단)

PUT은 ``canvas_key``(캔버스 키)를 **선택적으로** 함께 받는다 — 무인 운영에서
폰으로 알림을 받았을 때 "어느 전략이 낸 주문인가"에 답하기 위한 **라벨**이다.
이름으로 무엇을 실행할지 고르지 않는다: 실행되는 것은 활성화 시점에 저장된
스펙 본문이고, 라벨은 아예 다른 저장 키에 산다(``AutotradeStore``). 키를 안
보내는 것도 정상이다(저장하지 않은 초안 캔버스에는 이름이 없다).
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException

from ..autotrade.scheduler import AutotradeStore
from ..dependencies import get_ledger, get_settings, get_trade_client, require_owner
from ..nodes import PipelineSpec, format_unrun_role_wiring, unrun_role_wiring
from ..nodes.library.trade import TradeParams
from ..nodes.pipeline import format_param_error, paper_trade_node_ids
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


def _reject_unrun_role_wiring(spec: PipelineSpec) -> None:
    """무인 경로가 **실행하지 않는** 역할 배선이 있으면 활성 스펙이 될 수 없다.

    실테스트는 발굴 역할 하나만 실행한다(`nodes/pipeline.py` SubPipelineRunner).
    타점·퇴출·청산을 배선해 백테스트로 검증한 스펙을 그대로 활성화하면 계좌에서는
    **타점 없는 발굴-즉시진입 변형**이 돈다 — 이 저장소의 진단이 그 계열을 −14%로
    측정한 바로 그것이다. 경고가 아니라 거부인 이유: 활성화는 무인 데몬에 전략을
    맡기는 단발 행위라 "봤지만 넘긴" 경고가 그대로 몇 주간의 오작동이 된다.
    실테스트 4역할 지원 전까지는 **숨기지 않는 것**이 유일한 방어다.
    """
    violations = unrun_role_wiring(spec)
    if violations:
        raise HTTPException(
            status_code=422, detail=format_unrun_role_wiring(violations)
        )


def _reject_invalid_paper_params(spec: PipelineSpec) -> None:
    """실테스트 Trade 노드의 파라미터 계약을 **활성화 시점으로 앞당긴다**.

    여기서 안 보면 계약 위반은 15:40 스케줄러 스레드에서 처음 터지는데, 그
    경로에는 알림도 로그도 없다(감사 3-7) — 사용자는 "가동 중" 배지만 본다.
    검증은 ``TradeParams``에 위임한다: 청산 규칙 최소 1개(없으면 절대 팔지 않는
    봇)·max_positions 필수 같은 규칙을 API가 다시 적으면 두 벌이 갈린다.
    """
    paper_ids = paper_trade_node_ids(spec)
    for node in spec.nodes:
        if node.id not in paper_ids:
            continue
        try:
            TradeParams(**(node.params or {}))
        except Exception as e:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"활성 스펙의 Trade 노드 {node.id}(mode=실테스트) 파라미터가 "
                    f"무인 실행 계약을 어깁니다: {format_param_error(e)}"
                ),
            ) from e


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


def _drop_open_intents(ledger) -> int:
    """활성 스펙이 바뀌는 순간 **미집행 의도를 전부 만료**시킨다.

    발굴/발주가 갈린 뒤로 "어제 판정했고 아직 안 산 주문"이 원장에 살아
    있다. 그것을 그대로 두면 두 가지가 깨진다:
      1. 스펙 교체 — 새 전략을 활성화했는데 다음 개장에 **옛 전략의 주문**이
         나간다. 활성화 게이트가 네 겹으로 막아 온 "검증한 것과 다른 것이
         돈다"가 정확히 이 형태로 되살아난다.
      2. 비활성/재활성 — ADR 0005 개정 S4는 재활성을 *"현재 거래일부터
         전진, 과거일 backfill 없음"*으로 못 박았다. 중지 이전의 의도를
         집행하는 것은 그 결정에 정면으로 어긋난다.
    ``today+1``로 오늘 만든 의도까지 포함해 닫는다.
    """
    fn = getattr(ledger, "expire_open_intents", None)
    return fn(date.today() + timedelta(days=1)) if fn else 0


@owner_router.delete("/autotrade/active-spec")
def delete_active_spec(
    settings: SettingsStore = Depends(get_settings),
    ledger=Depends(get_ledger),
) -> dict:
    store = AutotradeStore(settings)
    store.clear_active_spec()
    _drop_open_intents(ledger)
    return store.status(ledger)


MAX_CANVAS_KEY_LEN = 200


def normalize_canvas_key(raw: str | None) -> str | None:
    """활성화 요청이 실어 보낸 캔버스 키 — **라벨로만 쓰이는 값**이다.

    검증이 형식뿐인 이유가 중요하다. 이 값으로 무엇을 실행할지 고르지 않으므로
    "존재하는 워크스페이스인가"를 확인할 이유가 없다 — 확인하면 오히려 이름이
    판정에 참여하는 구조가 되고, 저장하지 않은 초안 캔버스를 활성화하는 정상
    경로가 막힌다. 대신 **문구를 깨뜨리는 값**만 거른다: 알림 한 줄에 실리는
    라벨이라 줄바꿈·제어문자가 들어오면 텔레그램 문장이 갈라진다.

    빈 값은 오류가 아니라 **"이름 없음"**이다 — 초안 캔버스에는 이름이 없다.
    """
    value = (raw or "").strip()
    if not value:
        return None
    if len(value) > MAX_CANVAS_KEY_LEN:
        raise HTTPException(
            status_code=422,
            detail=(
                f"캔버스 키가 너무 깁니다 ({len(value)}자, 최대 "
                f"{MAX_CANVAS_KEY_LEN}자). 활성 스펙 이름은 알림 한 줄에 실립니다."
            ),
        )
    if any(ch in value for ch in "\r\n\t") or any(ord(ch) < 32 for ch in value):
        raise HTTPException(
            status_code=422,
            detail="캔버스 키에 줄바꿈·제어문자를 넣을 수 없습니다 (알림 문구가 갈라집니다).",
        )
    return value


@owner_router.put("/autotrade/active-spec")
def put_active_spec(
    spec: PipelineSpec,
    canvas_key: str | None = None,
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
    _reject_unrun_role_wiring(spec)
    _reject_invalid_paper_params(spec)
    # 라벨은 **본문 검증을 다 통과한 뒤에** 붙는다. 거부된 활성화가 이름만
    # 남기면 화면이 돌지 않는 전략의 이름을 보여 준다.
    key = normalize_canvas_key(canvas_key)
    store = AutotradeStore(settings)
    store.set_active_spec(spec.model_dump(mode="json"), canvas_key=key)
    _drop_open_intents(ledger)
    return store.status(ledger)


router.include_router(owner_router)
