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
from pathlib import Path
from typing import Any

from ..nodes import ExecutionContext, Pipeline, PipelineSpec, ai_run_violation_message
from ..run_history import RunHistory, RunRecord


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
    ) -> None:
        self._data_source = data_source
        self._run_history = run_history
        self._user_data_root = Path(user_data_root)

    def run(
        self,
        spec: PipelineSpec,
        *,
        workspace: str,
        cancel_event: threading.Event | None = None,
    ) -> RunRecord:
        """실행 후 런 기록을 반환. 백테스트가 아니면 실행 전에 ``ValueError``."""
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
        )
        daily_counts: dict[str, list[dict[str, Any]]] = {}

        def collect(event: dict[str, Any]) -> None:
            # 거래 0건 런은 결과 행이 없어 행-lift가 유실된다 — API 경로와
            # 같은 폴백을 여기서도 모은다 (api/pipeline.py의 emit_and_collect).
            if event.get("type") == "node_progress" and event.get("daily_node_counts"):
                daily_counts.setdefault(str(event.get("node_id")), []).extend(
                    event["daily_node_counts"]
                )

        result = Pipeline(spec).run_with_progress(
            context=context,
            progress_callback=collect,
            cancel_event=cancel_event,
        )
        return self._run_history.record(
            spec, result, workspace=workspace, daily_node_counts=daily_counts or None
        )
