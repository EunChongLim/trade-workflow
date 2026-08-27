"""Pipeline 실행 API — 동기 POST + WebSocket 진행 스트림 + 협력적 중단."""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ..data_sources import DataSource
from ..dependencies import (
    current_user_of,
    get_current_user,
    get_data_source,
    get_disclosure_source,
    get_issue_judge,
    get_news_judge,
    get_news_source,
    get_ledger,
    get_trade_client,
    get_user_stores,
    user_stores_of,
)
from ..nodes import (
    ExecutionContext,
    Pipeline,
    PipelineResult,
    PipelineSpec,
    forbidden_bypass_nodes,
    format_bypass_violations,
    format_owner_only_violations,
    owner_only_trade_nodes,
)
from ..nodes.errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineCancelledError,
    PipelineValidationError,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _json_default(o: Any) -> Any:
    """노드 결과 DataFrame에서 나온 비-JSON 타입을 직렬화 가능하게 변환.

    ``date``/``datetime``/``pd.Timestamp``(모두 ``datetime.date`` 하위 타입)는
    ISO 문자열로. 일반 노드 출력이 어떤 date 컬럼을 담아도 WS 직렬화가 깨지지
    않도록 하는 단일 경계 (예: Backtest의 entry_date/exit_date).
    """
    if isinstance(o, datetime.date):
        return o.isoformat()
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def reject_forbidden_bypass(spec: PipelineSpec) -> None:
    """우회 금지 카테고리(source/combine/meta)를 우회로 표시한 스펙은 422.

    엔진도 같은 위반을 ``PipelineValidationError``로 막지만(400), 이건
    "요청 내용이 의미상 잘못됐다"는 검증 실패라 HTTP 경계에선 422로 준다
    (프론트 validate.ts의 실행 전 차단과 같은 사유 — 이슈 07 B항).
    """
    violations = forbidden_bypass_nodes(spec)
    if violations:
        raise HTTPException(
            status_code=422, detail=format_bypass_violations(violations)
        )


def owner_only_violation_message(spec: PipelineSpec, *, is_owner: bool) -> str | None:
    """거래 평면 노드가 섞인 스펙을 **비소유자가** 실행하려 할 때의 사유 (이슈 15 C항).

    소유자면 언제나 ``None`` — ``실운영``의 전원 차단(ADR 0006)은 여기가 아니라
    노드 안이 판정한다. 두 가드를 겹치면 소유자에게 "소유자 전용입니다"라는
    엉뚱한 사유가 나가기 때문이다.

    REST와 WS가 **같은 함수**를 부른다. 실행 경로가 둘인데 판정이 하나여야
    한다는 것이 이 이슈의 핵심이라, 여기서 갈라지면 한쪽만 막힌 채로 남는다.
    """
    if is_owner:
        return None
    violations = owner_only_trade_nodes(spec)
    if not violations:
        return None
    return format_owner_only_violations(violations)


def _dump_event(event: dict[str, Any]) -> str:
    # starlette ``send_json``과 동일 파라미터 + date-safe 기본 인코더
    return json.dumps(
        event, separators=(",", ":"), ensure_ascii=False, default=_json_default
    )


@router.post("/pipeline/run", response_model=PipelineResult)
def run_pipeline(
    spec: PipelineSpec,
    workspace: str | None = None,
    data_source: DataSource = Depends(get_data_source),
    trade_client=Depends(get_trade_client),
    ledger=Depends(get_ledger),
    disclosure_source=Depends(get_disclosure_source),
    issue_judge=Depends(get_issue_judge),
    news_source=Depends(get_news_source),
    news_judge=Depends(get_news_judge),
    stores=Depends(get_user_stores),
    user=Depends(get_current_user),
) -> PipelineResult:
    # workspace(캔버스 키)는 검증 없이 그대로 기록 — None=외부 호출의 정직한
    # 표현 (스펙 §1). 형식 검증은 채팅 도구 경로의 몫.
    # `?workspace=`(빈 문자열)가 제3의 유령 값으로 기록되지 않도록 — WS 경로의 or None과 대칭.
    workspace = workspace or None
    reject_forbidden_bypass(spec)
    is_owner = user.role == "owner"
    # 실행 **전에** 거부한다 — 데이터 소스 호출도, 실행 이력 기록도 없이.
    denied = owner_only_violation_message(spec, is_owner=is_owner)
    if denied is not None:
        raise HTTPException(status_code=403, detail=denied)
    context = ExecutionContext(
        data_source=data_source,
        reference_time=spec.reference_time,
        trade_client=trade_client,
        ledger=ledger,
        disclosure_source=disclosure_source,
        issue_judge=issue_judge,
        news_source=news_source,
        news_judge=news_judge,
        # 이슈 14 D항 — 파일 쓰기 노드(엑셀·발굴 DB)의 경계. 이 밖으로는 못 쓴다.
        user_data_root=stores.root,
        # 이슈 15 C항 — 노드 안의 마지막 방어선이 볼 실행 주체.
        actor_is_owner=is_owner,
    )
    result = Pipeline(spec).run(context)
    stores.run_history.record(spec, result, workspace=workspace)
    return result


@router.post("/pipeline/cache-coverage")
def cache_coverage(
    spec: PipelineSpec,
    data_source: DataSource = Depends(get_data_source),
) -> dict[str, Any]:
    """실행 전 OHLCV 캐시 커버리지 사전 점검 (스펙 2026-06-12 §5).

    백테스트 trade 노드의 [start_date, end_date]와 소스 종목으로 미캐시 수를
    센다. 점검 불가(소스 미지원·기간 없음·coverage 미지원 data_source)는
    checkable=False — 프론트는 경고 없이 진행.
    """
    cov_fn = getattr(data_source, "ohlcv_coverage", None)
    periods: list[tuple[datetime.date, datetime.date]] = []
    for n in spec.nodes:
        p = n.params or {}
        if (
            n.type == "trade"
            and p.get("mode", "백테스트") == "백테스트"
            and p.get("start_date")
            and p.get("end_date")
        ):
            try:
                periods.append(
                    (
                        datetime.date.fromisoformat(str(p["start_date"])),
                        datetime.date.fromisoformat(str(p["end_date"])),
                    )
                )
            except ValueError:
                continue  # 편집 중 비정형 날짜 — 점검 불가로 조용히 skip (fail-open)
    if cov_fn is None or not periods:
        return {"checkable": False, "total": 0, "missing": 0}
    start = min(s for s, _ in periods)
    end = max(e for _, e in periods)
    tickers: set[str] = set()
    checkable = True
    for n in spec.nodes:
        p = n.params or {}
        if n.type == "custom_tickers_source":
            tickers.update(str(t) for t in (p.get("tickers") or []))
        elif n.type == "all_market_source":
            df = data_source.get_all_tickers(
                include_kosdaq=bool(p.get("include_kosdaq", False))
            )
            tickers.update(df["ticker"].astype(str).tolist())
        elif n.type in ("watchlist_source", "positions_source"):
            continue  # 엔진 주입 소스 — 발굴 경로 소스가 위에서 집계됨
        elif n.type.endswith("_source"):
            checkable = False  # 미지원 소스 — 근사 불가 표시
    if not tickers:
        return {"checkable": False, "total": 0, "missing": 0}
    cov = cov_fn(sorted(tickers), start, end)
    return {"checkable": checkable, **cov}


@router.websocket("/ws/pipeline/run")
async def run_pipeline_ws(websocket: WebSocket) -> None:
    """WebSocket으로 PipelineSpec 받아 실행하면서 노드 진행 이벤트 스트림.

    프로토콜:
      클라 → 서버: 첫 메시지로 ``{"spec": PipelineSpec.json}``
      클라 → 서버: 실행 중 ``{"type": "cancel"}`` 송신 시 협력적 중단
      서버 → 클라: ``{"type": "started"|"finished"|"error"|"cancelled", "node_id": ...}``
                   마지막 ``{"type": "done", "result": PipelineResult.json}``
                   또는 ``{"type": "cancelled"}`` / ``{"type": "fatal", "message": ...}``
    """
    await websocket.accept()
    try:
        first = await websocket.receive_json()
    except WebSocketDisconnect:
        return

    try:
        spec = PipelineSpec(**(first.get("spec") or {}))
    except ValidationError as e:
        await websocket.send_json({"type": "fatal", "message": str(e)})
        await websocket.close()
        return

    # 캔버스 키 — 첫 메시지의 workspace를 RunHistory 기록에 바인딩 (스펙 §1).
    # 검증 없음(None 허용) — run_in_thread가 클로저로 캡처.
    run_workspace: str | None = first.get("workspace") or None

    # 이슈 14 A항 — 실행 이력과 파일 출력 경계가 **접속한 사용자의 것**이다.
    stores = user_stores_of(websocket)
    if stores is None:  # pragma: no cover - 게이트가 먼저 끊는다
        await websocket.send_json({"type": "fatal", "message": "로그인이 필요합니다."})
        await websocket.close()
        return

    # 이슈 15 C항 — 거래 평면 가드. **워커 스레드를 띄우기 전에** 판정한다:
    # 실행이 시작되면 데이터 소스 호출·주문이 뒤따르므로 "실행 중 취소"로는
    # 늦다. REST와 같은 `owner_only_violation_message`를 쓴다.
    ws_user = current_user_of(websocket)
    ws_is_owner = getattr(ws_user, "role", None) == "owner"
    denied = owner_only_violation_message(spec, is_owner=ws_is_owner)
    if denied is not None:
        await websocket.send_json({"type": "fatal", "message": denied})
        await websocket.close()
        return

    data_source: DataSource = websocket.app.state.data_source
    trade_client = getattr(websocket.app.state, "trade_client", None)
    ledger = getattr(websocket.app.state, "ledger", None)
    disclosure_source = getattr(websocket.app.state, "disclosure_source", None)
    issue_judge = getattr(websocket.app.state, "issue_judge", None)
    news_source = getattr(websocket.app.state, "news_source", None)
    news_judge = getattr(websocket.app.state, "news_judge", None)
    cancel_event = threading.Event()
    event_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def emit(event: dict[str, Any]) -> None:
        # 워커 스레드에서 호출 — asyncio 큐로 thread-safe하게 전달
        loop.call_soon_threadsafe(event_queue.put_nowait, event)

    # trade 노드별 일별 카운트 누적 — 거래 0건 런은 결과 행이 없어 행-lift가
    # 유실되므로 record()의 폴백으로 전달 (워커 스레드 단일 접근이라 락 불요).
    daily_counts_acc: dict[str, list[dict[str, Any]]] = {}

    def emit_and_collect(event: dict[str, Any]) -> None:
        if event.get("type") == "node_progress" and event.get("daily_node_counts"):
            daily_counts_acc.setdefault(str(event.get("node_id")), []).extend(
                event["daily_node_counts"]
            )
        emit(event)

    def run_in_thread() -> None:
        try:
            context = ExecutionContext(
                data_source=data_source,
                reference_time=spec.reference_time,
                trade_client=trade_client,
                ledger=ledger,
                disclosure_source=disclosure_source,
                issue_judge=issue_judge,
                news_source=news_source,
                news_judge=news_judge,
                cancel_event=cancel_event,
                user_data_root=stores.root,
                actor_is_owner=ws_is_owner,
            )
            result = Pipeline(spec).run_with_progress(
                context=context,
                progress_callback=emit_and_collect,
                cancel_event=cancel_event,
            )
            stores.run_history.record(
                spec,
                result,
                workspace=run_workspace,
                daily_node_counts=daily_counts_acc or None,
            )
            emit({"type": "done", "result": result.model_dump()})
        except PipelineCancelledError as e:
            emit({"type": "cancelled", "message": str(e)})
        except PipelineValidationError as e:
            emit({"type": "fatal", "message": f"validation: {e}"})
        except NodeExecutionError as e:
            emit(
                {
                    "type": "fatal",
                    "message": str(e),
                    "node_id": e.node_id,
                    "node_type": e.node_type,
                }
            )
        except NodeContractError as e:
            emit(
                {
                    "type": "fatal",
                    "message": str(e),
                    "node_id": e.node_id,
                    "node_type": e.type_name,
                }
            )
        except Exception as e:
            logger.exception("Pipeline thread crashed")
            emit({"type": "fatal", "message": f"{type(e).__name__}: {e}"})

    worker = threading.Thread(target=run_in_thread, daemon=True)
    worker.start()

    async def pump_events() -> None:
        while True:
            event = await event_queue.get()
            try:
                text = _dump_event(event)
            except (TypeError, ValueError) as e:
                # 예상 못 한 비-직렬화 타입이라도 프론트가 "실행 중"에 고착되지
                # 않도록 fatal로 알린다 (메시지는 순수 문자열이라 안전).
                logger.exception("결과 직렬화 실패")
                await websocket.send_text(
                    _dump_event(
                        {"type": "fatal", "message": f"결과 직렬화 실패: {e}"}
                    )
                )
                return
            await websocket.send_text(text)
            if event["type"] in ("done", "cancelled", "fatal"):
                return

    async def pump_cancel_messages() -> None:
        try:
            while True:
                msg = await websocket.receive_json()
                if isinstance(msg, dict) and msg.get("type") == "cancel":
                    cancel_event.set()
                    return
        except WebSocketDisconnect:
            cancel_event.set()

    events_task = asyncio.create_task(pump_events())
    cancel_task = asyncio.create_task(pump_cancel_messages())

    try:
        done, pending = await asyncio.wait(
            {events_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
        )
        # events_task가 끝났으면 정상 종료, cancel_task가 먼저면 워커 완료까지 대기
        if events_task not in done:
            cancel_event.set()
            try:
                await events_task
            except Exception:
                logger.exception("events_task failed after cancel")
        for task in pending:
            task.cancel()
    finally:
        # 워커 정리 (cancel set 이후 자체 종료 대기, 데몬이라 강제 종료 가능)
        worker.join(timeout=2.0)
        try:
            await websocket.close()
        except RuntimeError:
            pass  # 이미 닫힘
