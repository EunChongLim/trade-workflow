"""턴 밖에서 계속 도는 백테스트 — 사용자 1인당 활성 런 레지스트리 (Task C1).

## 왜 턴 밖인가

``run_backtest``가 하던 일(파이프라인 시뮬레이션)은 몇 분에서 수십 분이 걸릴
수 있다 — 4년 백테스트를 헤드리스로 직접 돌려 봤더니 23분을 넘긴 시점에도
CPU를 쓰고 있었다. 채팅 턴은 대화 한 번이고 초 단위 응답을 기대한다. 계산이
턴에 묶이면 턴 타임아웃(기본 600초)이 계산 시간을 강제로 잘라 그때까지의
작업이 통째로 버려진다 — 같은 스펙으로 실제 2회 겪은 문제다.

``BacktestRunner.run()``은 손대지 않는다(그대로 동기) — 많은 테스트와 주문
경로 4겹 가드(스펙 판정→trade_client 없음→ledger 없음→actor_is_owner=False)가
이 동기 형태를 전제하기 때문이다. 이 모듈은 그 위에 데몬 스레드 한 겹만 얹는다
— ``runner.run()`` 안의 검증·가드는 백그라운드 스레드 안에서도 **그대로** 돈다.

## 사용자당 1건 — 큐가 아니라 거부

1인용 로컬 도구라 CPU가 하나다. 두 백테스트를 동시에 돌리면 둘 다 절반
속도로 돌 뿐 아무 이득이 없다. 그래서 이미 실행 중이면 새 실행을 큐에 넣지
않고 즉시 ``ValueError``로 거부한다 — AI가 사용자에게 "지금 도는 게 끝나면"
이라고 정직하게 말하게 하려는 것이지, 뒤에서 조용히 순서를 기다리게 하려는
게 아니다.

## 레지스트리 수명 — 재시작은 정말로 잊는다(그게 맞다)

in-memory다. 프로세스가 재시작되면 실행 중이던 스레드도 함께 죽어 계산이
실제로 멈춘다 — 그런데도 "아직 돈다"고 보고하면 그게 진짜 거짓말이 된다.
그래서 영속화하지 않는다. ``UserStores``가 ``run_history``와 나란히 사용자당
정확히 1개를 들고 있는다(user_data.py의 스토어 수명 규약과 동일한 이유).

## 취소 — 채팅 ⏹는 더 이상 여기 닿지 않는다

턴 안에서 블로킹할 때는 SDK 소비자가 ``aclose()``하면 어댑터가 턴의
``cancel_event``를 set()해 실행기까지 전파했다. 지금은 실행이 턴 밖으로
나갔으므로 그 경로가 없다 — 이 레지스트리가 만든 ``threading.Event``가
취소의 유일한 손잡이이고, REST ``POST /runs/active/cancel``이 그것을
set()하는 유일한 통로다(api/active_runs.py).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..nodes.errors import PipelineCancelledError

logger = logging.getLogger(__name__)

_TERMINAL_STATUSES = frozenset({"done", "error", "cancelled"})


@dataclass
class _ActiveRun:
    # 이 배경 작업 자신의 식별자다 — run_history가 기록하는 "진짜" run_id와는
    # 다른 값이다(그건 완료 후 ``result["run_id"]``에만 있다). 시작 시점엔
    # run_history의 run_id가 아직 존재하지 않는다(BacktestRunner.run()이
    # 완주해야 record()가 발급한다) — 그래서 이 작업 자체를 가리킬 별도 id가
    # 필요하고, 두 id를 같은 이름("run_id")으로 부르면 어느 쪽인지 호출부마다
    # 헷갈린다(Task C1 리뷰 실측: GET /run-history/{job_id}가 404 나는 사고).
    job_id: str
    workspace: str
    started_at: float
    cancel_event: threading.Event
    progress: dict[str, Any] | None = None
    status: str = "running"  # running | done | error | cancelled
    error: str | None = None
    finished_at: float | None = None
    # 완료 시 결과 참조 — result["run_id"]가 run_history의 **진짜** run_id다
    # (위 job_id와 이름이 겹치지 않도록 여기서도 분명히 적는다). read_run_status가
    # "결과는 어디서 보나"를 알려줄 근거.
    result: dict[str, Any] | None = None
    # 종료 스냅샷을 사용자가 UI(✕)로 "확인했다" — 사실의 삭제가 아니다.
    # 슬롯을 비우면 AI의 read_run_status가 마지막 실패 컨텍스트를 잃으므로,
    # 화면만 접고 사실은 남긴다. 새 런(start)이 새 슬롯을 만들며 자연 리셋.
    acknowledged: bool = False
    # 테스트/내부 동기화 전용 — sleep 없이 "백그라운드 스레드가 끝났다"를
    # 기다리기 위한 신호. 공개 스냅샷(snapshot())에는 싣지 않는다.
    done_event: threading.Event = field(default_factory=threading.Event, repr=False)


class ActiveRunRegistry:
    """사용자 1인당 활성 백테스트 슬롯 하나 — 진행 중 상태 + 마지막 종료 상태.

    ``UserStores``가 소유(사용자당 정확히 1개, 프로세스 재시작 시 소멸 —
    모듈 docstring 참조). 슬롯은 하나뿐이라 새 런이 시작되면 이전 런의 종료
    상태는 덮어써진다 — "마지막으로 끝난 런"은 항상 가장 최근 것 하나다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._run: _ActiveRun | None = None

    def start(self, workspace: str) -> _ActiveRun:
        """새 실행 슬롯을 연다. 이미 실행 중이면 무엇을·얼마나 도는 중인지 담아 거부한다."""
        with self._lock:
            current = self._run
            if current is not None and current.status == "running":
                elapsed = time.time() - current.started_at
                raise ValueError(
                    f"이미 {current.workspace!r} 백테스트가 {elapsed:.0f}초째 "
                    "실행 중이다 — 끝나거나 취소할 때까지 새 백테스트를 시작할 수 없다. "
                    "read_run_status로 진행을 확인하라."
                )
            run = _ActiveRun(
                job_id=uuid.uuid4().hex,
                workspace=workspace,
                started_at=time.time(),
                cancel_event=threading.Event(),
            )
            self._run = run
            return run

    def report_progress(self, job_id: str, progress: dict[str, Any]) -> None:
        """백그라운드 스레드가 진행을 보고한다 — job_id가 슬롯의 현재 주인일 때만 반영."""
        with self._lock:
            if self._run is not None and self._run.job_id == job_id:
                self._run.progress = progress

    def finish(
        self,
        job_id: str,
        *,
        status: str,
        error: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> None:
        """백그라운드 스레드가 종료를 보고한다 — done/error/cancelled 중 하나."""
        assert status in _TERMINAL_STATUSES, status  # 배선 사고 방어 — 내부 호출만
        with self._lock:
            if self._run is None or self._run.job_id != job_id:
                return
            self._run.status = status
            self._run.error = error
            self._run.result = result
            self._run.finished_at = time.time()
            self._run.done_event.set()

    def cancel(self) -> bool:
        """실행 중인 런에 취소 신호를 보낸다. 취소할 대상이 있었으면 True."""
        with self._lock:
            if self._run is None or self._run.status != "running":
                return False
            self._run.cancel_event.set()
            return True

    def acknowledge(self) -> bool:
        """종료(terminal) 스냅샷을 "확인함"으로 표시한다 — UI가 바를 접는 근거.

        running이거나 돈 적이 없으면 False — running 슬롯은 확인 대상이 아니고
        (그 자리는 [취소]가 쓴다), cancel_event는 어떤 경우에도 건드리지 않는다.
        슬롯 자체는 보존한다: dismiss는 사실의 삭제가 아니라 확인 완료다
        (read_run_status가 같은 슬롯을 읽는다).
        """
        with self._lock:
            if self._run is None or self._run.status not in _TERMINAL_STATUSES:
                return False
            self._run.acknowledged = True
            return True

    def snapshot(self) -> dict[str, Any] | None:
        """진행 중이면 그 상태, 아니면 마지막으로 끝난 런의 종료 상태. 아무 것도 없으면 None."""
        with self._lock:
            if self._run is None:
                return None
            r = self._run
            return {
                # job_id — 이 배경 작업의 식별자. run_history의 진짜 run_id는
                # 완료 후 result.run_id에서만 나온다(둘을 혼동하지 말 것).
                "job_id": r.job_id,
                "workspace": r.workspace,
                "status": r.status,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "progress": r.progress,
                "error": r.error,
                "result": r.result,
                "acknowledged": r.acknowledged,
            }

    def wait_until_finished(self, job_id: str, timeout: float = 5.0) -> bool:
        """테스트 전용 — sleep 대신 이걸로 백그라운드 스레드 완료를 결정론적으로 기다린다.

        슬롯이 이미 다른 run으로 넘어갔거나 애초에 이 job_id를 모르면(레지스트리
        재사용 등) 즉시 True — 기다릴 대상이 없다는 뜻이다.
        """
        with self._lock:
            run = self._run
        if run is None or run.job_id != job_id:
            return True
        return run.done_event.wait(timeout=timeout)


def start_background_run(
    runner: Any,
    registry: ActiveRunRegistry,
    spec: Any,
    *,
    workspace: str,
    origin: str | None = None,
) -> dict[str, Any]:
    """``runner.run()``을 데몬 스레드로 감싸 턴 밖에서 계속 돌린다. 반환은 즉시.

    이미 실행 중이면 스레드를 만들기도 전에 ``registry.start()``가 던지는
    ``ValueError``가 그대로 위로 샌다 — 두 번째 호출이 첫 실행의 슬롯을
    가로채는 일은 없다.

    ``runner.run()`` 자체는 그대로다 — 스펙 판정(``ai_run_violation_message``)
    ·주문 경로 차단(trade_client=None·ledger=None·actor_is_owner=False)이
    전부 이 스레드 안에서도 동일하게 적용된다(그 판정이 실패하면 ``run()``이
    즉시 ``ValueError``를 던지고, 아래 ``except``가 그걸 "error" 종료 상태로
    기록한다 — 콜 스택만 스레드로 옮겨졌을 뿐 판정 로직은 하나도 바뀌지 않는다).
    """
    run = registry.start(workspace)

    def _worker() -> None:
        def _progress(payload: dict[str, Any]) -> None:
            registry.report_progress(run.job_id, payload)

        try:
            try:
                rec = runner.run(
                    spec,
                    workspace=workspace,
                    origin=origin,
                    cancel_event=run.cancel_event,
                    progress=_progress,
                )
            except PipelineCancelledError:
                registry.finish(run.job_id, status="cancelled")
            except Exception as e:  # noqa: BLE001 — 백그라운드 스레드의 최후 방어선.
                # 여기서 못 잡으면 데몬 스레드가 예외를 그냥 삼키고 사라져 사용자는
                # "결과가 영영 안 온다"만 보게 된다 — 실패도 상태로 남겨야 한다.
                logger.warning("배경 백테스트 실패(workspace=%s): %s", workspace, e)
                registry.finish(run.job_id, status="error", error=str(e))
            else:
                registry.finish(
                    run.job_id,
                    status="done",
                    # run_id는 여기(run_history 기록)에서만 진짜다 — job_id와
                    # 혼동하지 않도록 result 안에 한 번 더 감싼다.
                    result={
                        "run_id": rec.run_id,
                        "experiment_index": rec.experiment_index,
                        "in_sample_repeat": rec.in_sample_repeat,
                    },
                )
        finally:
            # `except Exception`은 SystemExit·GeneratorExit 같은 BaseException을
            # 못 잡는다 — 그러면 위 세 분기 중 어느 것도 못 돌고 finish()가 전혀
            # 안 불려, 슬롯이 "running"으로 영원히 박제된다(스레드는 죽었는데
            # registry.start()는 이후 모든 실행을 계속 거부한다 — 리뷰 Important 1).
            # done_event가 아직 안 섰다는 건 위에서 finish()가 못 불렸다는 뜻이니,
            # 여기서 마지막으로 한 번 강제 종료를 기록한다 — 모든 탈출 경로가
            # 반드시 terminal write 하나를 갖게 하는 보장(방어의 마지막 겹).
            if not run.done_event.is_set():
                registry.finish(
                    run.job_id,
                    status="error",
                    error="배경 스레드가 비정상 종료됐다",
                )

    threading.Thread(target=_worker, name="backtest-bg", daemon=True).start()
    # job_id — 이 배경 작업 자체의 식별자. run_history의 진짜 run_id가 아니다
    # (완료 후 read_run_status의 result.run_id로만 나온다).
    return {"job_id": run.job_id, "workspace": workspace, "status": "started"}
