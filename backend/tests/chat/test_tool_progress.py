"""run_backtest의 진행 보이스(tool_progress) — 블로킹 중에도 실시간 도착 + 스로틀.

이 이슈의 근본 원인은 "콜백은 배선됐지만 블로킹 중엔 안 불린다"였다 — 그래서
콜백을 직접 호출해 통과시키는 테스트는 아무것도 증명하지 못한다(스펙 지시).
아래 테스트는 실제로 ``ChatToolService.run_backtest``를 완주시켜 콜백이
파이프라인 진행 중 순차로 도착하는지, 그리고 고빈도 node_progress가 실제로
눌려 보내지는지를 본다.

``simple_backtest_spec``은 custom_tickers_source(src) → trade(bt, 메타 노드)
2개 노드다. src는 메타-전용 상류라 top-level에서 "skipped"만 내고 우리
collect()는 skipped를 진행 보이스 대상 밖으로 거르므로(§backtest_runner.py),
아래에서 관찰되는 진행 이벤트는 전부 node_id="bt"다 — 실측(직접 실행)으로
확인한 실제 이벤트 순서: started → node_progress(done=1,total=7) → finished.
"""

from __future__ import annotations

from swing_trader.chat.backtest_runner import BacktestRunner
from swing_trader.nodes import Pipeline
from swing_trader.run_history import RunHistory


def test_progress_events_arrive_during_run_in_pipeline_order(svc_with_runner, saved_ai_spec):
    """콜백이 파이프라인 진행 순서대로 순차 도착 — 턴 끝난 뒤 한 뭉치로 오는 게 아니다.

    set_progress_callback은 agent.py가 매 턴 emit에 직결하는 것과 같은 방식 —
    여기서는 그 배선을 그대로 재현해 실제 run_backtest 완주 경로로 검증한다.
    """
    events: list[dict] = []
    svc_with_runner.set_progress_callback(events.append)

    out = svc_with_runner.run_backtest("ai", "exp-1")

    assert out["run_id"]  # 백테스트는 정상 완주했다
    assert events, "진행 이벤트가 하나도 안 왔다 — 콜백이 배선만 되고 안 불린 것"

    phase_codes = [e["phase_code"] for e in events]
    assert phase_codes[0] == "started"
    assert phase_codes[-1] == "finished"
    assert phase_codes.count("started") == 1
    assert phase_codes.count("finished") == 1
    # started와 finished 사이에 최소 1개의 node_progress가 끼어 있다 — 즉
    # collect()가 "시작"과 "완료" 두 번만 부른 게 아니라 그 사이 진행(1/7일
    # 등)도 실제로 도착했다는 증거(=진짜 실행 중 배달, 사후 요약 아님).
    assert "node_progress" in phase_codes[1:-1]

    assert all(e["node_id"] == "bt" for e in events)
    assert all(e["tool"] == "run_backtest" for e in events)
    assert all(e["workspace"] == "ai/exp-1" for e in events)
    assert {"tool", "workspace", "node_id", "phase", "phase_code", "done", "total",
            "elapsed_sec"} <= events[0].keys()
    # elapsed_sec은 run() 시작 기준 단조 비감소 — 실제 시간 흐름을 반영한다.
    assert events[0]["elapsed_sec"] <= events[-1]["elapsed_sec"]


def test_progress_callback_is_reset_after_run_so_stale_calls_are_impossible(
    svc_with_runner, saved_ai_spec
):
    """set_progress_callback(None)으로 되돌리면 이후 실행은 그 콜백을 다시 안 부른다.

    agent.py의 _run_turn이 finally에서 하는 정리를 서비스 레벨에서 재현 — 다음
    턴이 이전 턴의(이미 닫힌) 큐를 향해 emit하는 사고를 막는 계약을 고정한다.
    """
    events: list[dict] = []
    svc_with_runner.set_progress_callback(events.append)
    svc_with_runner.run_backtest("ai", "exp-1")
    assert events

    svc_with_runner.set_progress_callback(None)
    events.clear()
    svc_with_runner.run_backtest("ai", "exp-1")
    assert events == [], "콜백을 None으로 되돌렸는데도 이전 콜백이 다시 불렸다"


def test_node_progress_is_throttled_but_lifecycle_events_always_pass(
    tmp_path, fake_data_source, simple_backtest_spec, monkeypatch
):
    """고빈도 node_progress 폭주 → 2초 스로틀로 소수만 전달, started/finished는 항상 통과.

    실제 4년 백테스트가 수백~수천 개의 일별 tick을 낼 수 있다는 것을 실행
    시간을 기다리지 않고 재현하기 위해, Pipeline.run_with_progress를 감싸
    "진짜 실행 전에 합성 node_progress 1000개를 먼저 흘려보내는" 스파이로
    바꾼다 — BacktestRunner.run()의 실제 progress_callback(collect)이 그
    합성 이벤트들을 받는 것은 실제 배선 그대로다(test_backtest_runner.py의
    Pipeline.run_with_progress 스파이 패턴 재사용). 시계는 monkeypatch로
    고정 간격 전진시켜 결정론적으로 만든다 — collect()는 매번 새로
    ``time.monotonic()``을 호출하므로 몽키패치가 그대로 반영된다(반면
    nodes/progress.py 자체의 0.4초 스로틀은 import 시점에 clock 기본값이
    고정 바인딩돼 있어 이 몽키패치의 영향을 받지 않는다 — 그래서 여기선
    실제 노드 루프가 아니라 합성 이벤트로 홍수를 만든다).
    """
    from swing_trader.chat import backtest_runner as runner_mod

    fake_now = [0.0]

    def fake_monotonic() -> float:
        return fake_now[0]

    monkeypatch.setattr(runner_mod.time, "monotonic", fake_monotonic)

    original_run_with_progress = Pipeline.run_with_progress

    def flood_then_run(self, *, context, progress_callback=None, cancel_event=None):
        # 합성 node_progress 1000개 — 매 호출마다 시계를 10ms 전진(총 10초 분량).
        # 2초 스로틀이면 대략 10s / 2s + 1(첫 tick) ≈ 6개 안팎만 통과해야 한다.
        if progress_callback is not None:
            for i in range(1000):
                fake_now[0] += 0.01
                progress_callback(
                    {"type": "node_progress", "node_id": "bt", "done": i, "total": 1000}
                )
        return original_run_with_progress(
            self, context=context, progress_callback=progress_callback,
            cancel_event=cancel_event,
        )

    monkeypatch.setattr(Pipeline, "run_with_progress", flood_then_run)

    received: list[dict] = []
    runner = BacktestRunner(
        data_source=fake_data_source,
        run_history=RunHistory(),
        user_data_root=tmp_path,
    )
    runner.run(simple_backtest_spec, workspace="ai/exp-1", progress=received.append)

    node_progress_received = [e for e in received if e["phase_code"] == "node_progress"]
    # 1000개 중 극소수만 통과했다 — 스로틀이 실제로 걸렸다는 증거.
    assert 0 < len(node_progress_received) <= 10, (
        f"스로틀이 안 걸린 것으로 보인다 — {len(node_progress_received)}개 통과"
    )

    # 노드 lifecycle(started/finished)은 홍수와 무관하게 전부 전달돼야 한다 —
    # 실제 파이프라인(bt 노드)이 완주하며 낸 이벤트.
    lifecycle_codes = [e["phase_code"] for e in received if e["phase_code"] != "node_progress"]
    assert "started" in lifecycle_codes
    assert "finished" in lifecycle_codes
