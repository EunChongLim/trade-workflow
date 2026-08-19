"""스케줄러가 **실제로** 알림 잡 셋을 건다 (S1).

함수만 있고 아무도 부르지 않는 알림은 없는 알림이다 — 이 저장소에서 이미
한 번 겪은 형태다("함수는 있는데 chat_id가 없어 전부 생략"). 배선을 여기서
못 박는다: 잡 이름·시각·타임존, 그리고 각 잡에 무엇이 주입되는가.

``BackgroundScheduler``를 기록기로 갈아 끼우므로 **실 스레드도 실 호출도 없다.**
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from swing_trader.autotrade.daily import (
    BRIEFING_HOUR,
    BRIEFING_MINUTE,
    CLOSE_HOUR,
    CLOSE_MINUTE,
    FILL_CHECK_HOUR,
    FILL_CHECK_MINUTE,
)
from swing_trader.autotrade.execute import OPEN_HOUR, OPEN_MINUTE
from swing_trader.autotrade.scheduler import EOD_HOUR, EOD_MINUTE


class _RecordingScheduler:
    def __init__(self):
        self.jobs: list[tuple] = []
        self.started = False

    def add_job(self, fn, trigger, args=None, **kw):
        self.jobs.append((fn, trigger, tuple(args or ()), kw))

    def start(self):
        self.started = True


@pytest.fixture()
def wired(monkeypatch, tmp_path):
    import apscheduler.schedulers.background as bg

    from swing_trader.main import start_autotrade_scheduler

    recorder = _RecordingScheduler()
    monkeypatch.setattr(bg, "BackgroundScheduler", lambda *a, **k: recorder)
    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=object(), ledger=object(), data_source=object(),
            trade_client=object(),
        )
    )
    start_autotrade_scheduler(app)
    return recorder


def _cron_times(recorder):
    return {
        (kw.get("hour"), kw.get("minute"))
        for _, trigger, _, kw in recorder.jobs
        if trigger == "cron"
    }


def test_all_five_cron_jobs_are_registered(wired):
    assert _cron_times(wired) == {
        (EOD_HOUR, EOD_MINUTE),            # 발굴 15:40
        (OPEN_HOUR, OPEN_MINUTE),          # 발주 09:05
        (BRIEFING_HOUR, BRIEFING_MINUTE),  # 아침 브리핑 08:30
        (FILL_CHECK_HOUR, FILL_CHECK_MINUTE),  # 체결 후속 확인 09:20
        (CLOSE_HOUR, CLOSE_MINUTE),        # 마감 보고 16:00
    }


def test_the_notification_times_are_what_the_user_asked_for():
    """PRD §4 S1이 고른 시각 그대로 — 08:30 / 16:00."""
    assert (BRIEFING_HOUR, BRIEFING_MINUTE) == (8, 30)
    assert (CLOSE_HOUR, CLOSE_MINUTE) == (16, 0)


def test_every_cron_job_runs_in_seoul_time(wired):
    for _, trigger, _, kw in wired.jobs:
        if trigger == "cron":
            assert str(kw["timezone"]) == "Asia/Seoul"


def test_notification_jobs_have_no_startup_catchup(wired):
    """재기동할 때마다 지난 브리핑이 다시 오면 알림이 소음이 된다.

    ``date`` 잡(기동 즉시 1회)은 발굴·발주 **둘뿐**이어야 한다 — 그 둘은
    계좌 상태를 따라잡는 것이라 목적이 다르다.
    """
    date_jobs = [j for j in wired.jobs if j[1] == "date"]

    assert len(date_jobs) == 2
    assert all(args == ("startup-catchup",) for _, _, args, _ in date_jobs)


def test_the_scheduler_actually_starts(wired):
    assert wired.started is True


def test_notification_jobs_survive_a_broken_tick(wired, caplog):
    """APScheduler가 예외를 조용히 삼키는 경로를 남기지 않는다.

    잡에 주입된 앱 상태가 통짜 ``object()``라 틱은 반드시 안에서 터진다 —
    그런데도 호출은 raise 없이 끝나고 **실패가 로그에 남는다**.
    """
    import logging

    close_job = next(
        fn for fn, trigger, _, kw in wired.jobs
        if trigger == "cron" and (kw.get("hour"), kw.get("minute")) == (
            CLOSE_HOUR, CLOSE_MINUTE
        )
    )

    with caplog.at_level(logging.ERROR, logger="swing_trader.autotrade.tick"):
        close_job("cron")  # raise가 밖으로 새지 않는다

    assert "마감 보고" in caplog.text
