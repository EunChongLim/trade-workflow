"""턴 타임아웃 안내 문구 — "돌린 것이 전부 날아갔다"로 읽히지 않게 (Task 6 §5).

실행 횟수 상한이 없으므로 실질적 경계는 턴 타임아웃 하나다(스펙 §4⑤). 타임아웃
전에 실행된 백테스트는 실험 목록(list_runs)에 남아 있으므로, 문구가 그 사실을
숫자로 말해야 사용자가 "재시도=처음부터"로 오해하지 않는다.
"""

from __future__ import annotations

import pytest

from swing_trader.chat.agent import ClaudeAgentAdapter
from swing_trader.settings import SettingsStore


def _mk_adapter(tmp_path, svc):
    store = SettingsStore(tmp_path / "settings.json")
    return ClaudeAgentAdapter(svc, settings=store, state_dir=tmp_path / "chat")


@pytest.fixture()
def adapter_with_pending_backtests(tmp_path, svc):
    """타임아웃 시점에 백테스트가 이미 2회 시작된 상태를 흉내낸다.

    _pending_actions는 아직 drain(큐로 이동)되지 않은 이번 턴의 행동 이벤트다 —
    타임아웃 문구는 이 목록에서 kind=backtest_started만 골라 센다(Task C1:
    run_backtest가 배경 스레드로 넘어가며 "실행 완료" 대신 "시작"만 기록한다).
    """
    adapter = _mk_adapter(tmp_path, svc)
    adapter._pending_actions = [
        {"kind": "backtest_started", "run_id": "r1"},
        {"kind": "workspace_written"},  # 백테스트가 아닌 행동도 섞여 있다 — 골라 세야 한다
        {"kind": "backtest_started", "run_id": "r2"},
    ]
    return adapter


def test_timeout_message_reports_runs_so_far(adapter_with_pending_backtests):
    msg = adapter_with_pending_backtests.timeout_message(600.0)
    assert "600초" in msg
    assert "2회 시작" in msg


def test_timeout_message_omits_tail_when_nothing_ran(tmp_path, svc):
    """실행된 백테스트가 없으면 "0회 실행" 같은 어색한 문구 대신 꼬리를 아예 뺀다."""
    adapter = _mk_adapter(tmp_path, svc)
    assert adapter.timeout_message(600.0) == "응답 시간 초과(600초) — 다시 시도해 주세요."
