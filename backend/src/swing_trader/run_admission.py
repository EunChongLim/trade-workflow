"""공유 KIS 예산의 최소 공정성 — 사용자당 동시 실행 상한 (이슈 17 D항).

## 문제

``max_inflight``(동시 in-flight KIS 요청 캡)는 **공유 ``KisClient`` 하나**에
걸린다(ADR 0004, 소유자 전용 설정 — 이슈 14 C항). 전체시장 스캔은 종목당 1요청씩
수백 건을 밀어 넣으므로, 한 사람이 백테스트 여러 개를 동시에 띄우면 그 사람의
워커들이 캡을 계속 채워 **나머지 사용자는 굶는다**.

## 해법 — 스케줄러가 아니라 상한 하나

정교한 공정 스케줄러(가중치·큐·선점)를 만들지 않는다. 소수 사용자 전제이므로
**사용자당 동시 실행 1건**이면 독점이 사라진다. 한 사람이 아무리 많이 눌러도
공유 예산에 대한 그의 지분은 "실행 1개분"으로 고정된다.

## 기다리게 하지 않고 **즉시 알려 준다**

두 번째 실행을 큐에 넣고 조용히 재우면 사용자에겐 "멈춘 화면"으로 보인다.
그래서 큐 대신 **바로 거절하고, 이미 있는 진행률 채널로 이유를 말한다**:

  - ``POST /pipeline/run`` → 429 + ``code="run_slot_busy"``
  - ``WS /ws/pipeline/run`` → 핸드셰이크를 **정상 수립한 뒤** 실행 이벤트 스트림에
    ``{"type": "fatal", "message": ...}`` 한 건을 흘리고 닫는다. 프론트는 이미
    ``fatal``을 결과 패널에 그리고 있으므로 **새 UI가 필요 없다**.
    (핸드셰이크를 거절하면 브라우저에는 close code 1006만 남아 이유가 사라진다.)

## 단일 워커 전제

상한은 프로세스 안의 ``threading.Lock`` + 카운터다. 저장소 락들과 같은 전제이며,
워커를 늘리면 이 상한도 워커 수만큼 갈라진다 (deployment.py 참조).
"""

from __future__ import annotations

import json
import threading

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .accounts.gate import SCOPE_USER_KEY, route_path

# 한 사용자가 동시에 돌릴 수 있는 파이프라인 실행 수.
MAX_CONCURRENT_RUNS_PER_USER = 1

# 공유 예산을 실제로 소비하는 실행 진입점. (메서드, 경로) — WS는 메서드가 없다.
RUN_HTTP_ROUTES: frozenset[tuple[str, str]] = frozenset({("POST", "/pipeline/run")})
RUN_WS_ROUTES: frozenset[str] = frozenset({"/ws/pipeline/run"})

BUSY_CODE = "run_slot_busy"
BUSY_MESSAGE = (
    "이미 실행 중인 파이프라인이 있습니다. "
    f"시장 데이터(KIS) 호출 예산을 여러 사용자가 나눠 쓰기 때문에 "
    f"한 사람당 동시 실행은 {MAX_CONCURRENT_RUNS_PER_USER}건으로 제한됩니다 — "
    "진행 중인 실행이 끝나거나 중지된 뒤 다시 시도하세요."
)


class RunSlots:
    """사용자별 동시 실행 카운터. 획득 실패는 **기다리지 않고 즉시 False**."""

    def __init__(self, limit: int = MAX_CONCURRENT_RUNS_PER_USER) -> None:
        self._limit = limit
        self._lock = threading.Lock()
        self._active: dict[str, int] = {}

    def try_acquire(self, user_id: str) -> bool:
        with self._lock:
            if self._active.get(user_id, 0) >= self._limit:
                return False
            self._active[user_id] = self._active.get(user_id, 0) + 1
            return True

    def release(self, user_id: str) -> None:
        with self._lock:
            remaining = self._active.get(user_id, 0) - 1
            if remaining > 0:
                self._active[user_id] = remaining
            else:
                self._active.pop(user_id, None)

    def active(self, user_id: str) -> int:
        with self._lock:
            return self._active.get(user_id, 0)


class RunAdmissionMiddleware:
    """실행 진입점에서만 도는 얇은 입장 통제.

    **게이트 안쪽**에 배선한다 — 게이트가 ``scope``에 심어 둔 사용자를 읽어야
    하기 때문이다(미인증은 이미 게이트가 끊었다). 사용자를 못 읽으면 아무것도
    하지 않고 통과시킨다: 이 미들웨어는 인증 판정을 겸하지 않는다.
    """

    def __init__(self, app: ASGIApp, slots: RunSlots | None = None) -> None:
        self.app = app
        self.slots = slots or RunSlots()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        path = route_path(scope)
        if kind == "websocket":
            is_run = path in RUN_WS_ROUTES
        else:
            is_run = (scope["method"].upper(), path) in RUN_HTTP_ROUTES
        user = scope.get(SCOPE_USER_KEY)
        if not is_run or user is None:
            await self.app(scope, receive, send)
            return

        user_id = getattr(user, "id", None)
        if user_id is None or not self.slots.try_acquire(user_id):
            await self._busy(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self.slots.release(user_id)

    async def _busy(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            message = await receive()
            if message["type"] != "websocket.connect":  # pragma: no cover - 방어
                return
            # 핸드셰이크를 **수립한 뒤** 진행률 채널로 이유를 말한다 — 거절하면
            # 브라우저에 남는 건 close code 1006뿐이라 사용자가 이유를 못 본다.
            await send({"type": "websocket.accept"})
            await send(
                {
                    "type": "websocket.send",
                    "text": json.dumps(
                        {"type": "fatal", "message": BUSY_MESSAGE},
                        ensure_ascii=False,
                    ),
                }
            )
            await send({"type": "websocket.close", "code": 1000, "reason": BUSY_CODE})
            return
        response = JSONResponse(
            status_code=429,
            content={"detail": BUSY_MESSAGE, "code": BUSY_CODE},
        )
        await response(scope, receive, send)
