"""앱 내 AI의 백테스트 실행 — 사용자의 실행과 **같은 코드**를 탄다 (연구실 설계 §2).

경로가 둘이면 결과를 나란히 놓고 비교할 수 없고 한쪽에만 걸리는 버그가 생긴다
(``owner_only_violation_message``가 REST·WS 공용인 것과 같은 이유). 그래서
``Pipeline.run_with_progress`` + ``RunHistory.record``를 그대로 재사용하고,
다른 것은 **컨텍스트에서 주문 경로를 잘라내는 것** 하나뿐이다.

방어 4겹 — ①스펙 판정 ②trade_client 없음 ③ledger 없음 ④actor_is_owner=False
(trade 노드 안의 마지막 방어선이 ``is False``에 걸린다). ①이 뚫려도 나머지가
각각 독립으로 막는다 (설계 §4 — 주문 경로 가드는 4겹).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..nodes import ExecutionContext, Pipeline, PipelineSpec, ai_run_violation_message
from ..run_history import RunHistory, RunRecord

# node_progress(고빈도 종목·영업일 루프 tick)는 이 간격보다 자주 진행 콜백으로
# 내보내지 않는다 — 4년 백테스트가 수백~수천 tick을 만들어도 소켓은 조용하다.
# 노드 lifecycle(started/finished/error)은 스로틀 대상이 아니다 — 드물고,
# UI가 "지금 어느 노드인지"를 놓치면 안 되기 때문.
_PROGRESS_THROTTLE_SEC = 2.0

_PHASE_LABELS = {
    "started": "시작",
    "finished": "완료",
    "error": "오류",
    "node_progress": "진행 중",
}


class BacktestRunner:
    """캔버스 스펙 하나를 인프로세스에서 돌리고 런 기록을 남긴다.

    FastAPI를 모른다 — ``data_source``는 duck-typed로 주입받는다
    (``ChatToolService``와 같은 규약).
    """

    def __init__(
        self,
        *,
        data_source: Any,
        run_history: RunHistory,
        user_data_root: Path,
        disclosure_source: Any | None = None,
        issue_judge: Any | None = None,
        news_source: Any | None = None,
        news_judge: Any | None = None,
    ) -> None:
        self._data_source = data_source
        self._run_history = run_history
        self._user_data_root = Path(user_data_root)
        # LLM 노드 어댑터 4종 — 사용자 실행(api/pipeline)과 같은 것을 받아야
        # AI 실행 결과를 나란히 비교할 수 있다(경로가 둘이면 안 된다는 모듈
        # docstring의 이유 그대로). 미배선이면 해당 노드가 명확히 거부한다.
        self._disclosure_source = disclosure_source
        self._issue_judge = issue_judge
        self._news_source = news_source
        self._news_judge = news_judge

    def run(
        self,
        spec: PipelineSpec,
        *,
        workspace: str,
        origin: str | None = None,
        cancel_event: threading.Event | None = None,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> RunRecord:
        """실행 후 런 기록을 반환. 백테스트가 아니면 실행 전에 ``ValueError``.

        ``progress``(선택)는 파이프라인 진행을 실시간으로 받는다 — 어댑터가
        이걸 emit에 직결해 두면(chat/agent.py ``_run_turn``), SDK 루프
        스레드가 이 ``run()`` 안에서 블로킹 중이어도 진행이 메인 루프로
        thread-safe 배달된다(SDK가 메시지를 안 내보내는 동안에도). 노드
        started/finished/error는 항상 전달하고, 고빈도 node_progress만
        ``_PROGRESS_THROTTLE_SEC``로 눌러 보낸다."""
        denied = ai_run_violation_message(spec)
        if denied is not None:
            raise ValueError(denied)

        context = ExecutionContext(
            data_source=self._data_source,
            reference_time=spec.reference_time,
            # ── 주문 경로를 잘라낸다 ────────────────────────────────────
            # 모드 잠금이 이미 막지만, 클라이언트 자체를 주지 않으면
            # 판정이 뚫려도 주문할 대상이 없다. actor_is_owner=False는
            # trade 노드 안의 마지막 방어선(trade.py의 ``is False``)에
            # 걸리는 값 — 3-값 계약에서 None(=소유자 자동화)이 아니라
            # False여야 막힌다.
            trade_client=None,
            ledger=None,
            actor_is_owner=False,
            # ────────────────────────────────────────────────────────────
            cancel_event=cancel_event,
            user_data_root=self._user_data_root,
            disclosure_source=self._disclosure_source,
            issue_judge=self._issue_judge,
            news_source=self._news_source,
            news_judge=self._news_judge,
        )
        daily_counts: dict[str, list[dict[str, Any]]] = {}

        # 진행 콜백의 스로틀 상태 — run() 시작을 기점으로 elapsed_sec을 재고,
        # node_progress의 마지막 전달 시각을 기억한다(started/finished/error는
        # 항상 통과라 별도 상태 불필요).
        started_at = time.monotonic()
        last_progress_emit: float | None = None

        def collect(event: dict[str, Any]) -> None:
            # 거래 0건 런은 결과 행이 없어 행-lift가 유실된다 — API 경로와
            # 같은 폴백을 여기서도 모은다 (api/pipeline.py의 emit_and_collect).
            if event.get("type") == "node_progress" and event.get("daily_node_counts"):
                daily_counts.setdefault(str(event.get("node_id")), []).extend(
                    event["daily_node_counts"]
                )
            if progress is None:
                # 리스너가 없다(fix round 1 Minor) — ChatToolService가 리스너
                # 없을 땐 no-op가 아니라 진짜 None을 넘긴다(§tools.py). 여기서
                # 조용히 빠져야 스로틀 장부(now/last_progress_emit 갱신)와
                # payload dict 구성까지 리스너 없이 매번 도는 죽은 일이 안 된다.
                return
            nonlocal last_progress_emit
            etype = event.get("type")
            if etype == "node_progress":
                now = time.monotonic()
                if (
                    last_progress_emit is not None
                    and now - last_progress_emit < _PROGRESS_THROTTLE_SEC
                ):
                    # 스로틀 — 이 tick은 건너뛴다(소켓 폭주 방지). **의도적으로**
                    # 마지막 node_progress가 눌려 사라질 수 있다(예: done=999/1000
                    # 직전 tick이 2초 창에 걸려 버려짐) — finished가 항상
                    # 뒤따라 전체 phase 전환(“완료”)을 알리므로 UI가 “멈춘
                    # 것처럼” 보일 일은 없다. 마지막 tick까지 보존하려고
                    # 스로틀에 예외를 두지 않는다(fix round 1 리뷰에서 확인·유지).
                    return
                last_progress_emit = now
            elif etype not in ("started", "finished", "error"):
                return  # skipped/cancelled 등은 진행 보이스 대상 밖 — 필요해지면 확장
            progress({
                "tool": "run_backtest",
                "workspace": workspace,
                "node_id": event.get("node_id"),
                # phase = 화면에 바로 찍을 한글 라벨. phase_code = 프론트가
                # 분기(아이콘·색)에 쓸 안정 키 — 한글 문자열 비교로 로직을
                # 짜게 하지 않으려고 원본 파이프라인 이벤트 타입을 나란히 싣는다.
                "phase": _PHASE_LABELS.get(etype, etype),
                "phase_code": etype,
                "done": event.get("done"),
                "total": event.get("total"),
                "elapsed_sec": round(time.monotonic() - started_at, 1),
            })

        result = Pipeline(spec).run_with_progress(
            context=context,
            progress_callback=collect,
            cancel_event=cancel_event,
        )
        return self._run_history.record(
            spec,
            result,
            workspace=workspace,
            daily_node_counts=daily_counts or None,
            origin=origin,
        )
