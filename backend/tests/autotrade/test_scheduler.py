"""S4 EOD 스케줄러 — AutotradeStore + run_eod 단위 테스트.

결정적: 주입 now/fake calendar/fake ledger/real SettingsStore(tmp)/fake
run_pipeline. APScheduler·실시간 비의존 (ADR 0005 개정 2026-05-20 S4).
"""

from __future__ import annotations

from datetime import date, datetime

from swing_trader.autotrade.scheduler import AutotradeStore, eod_tick, run_eod
from swing_trader.settings import SettingsStore


class _FakeLedger:
    def __init__(self, last=None, processed=()):
        self._last = last
        self._processed = set(processed)

    def last_processed_trade_day(self):
        return self._last

    def is_trade_day_processed(self, d):
        return d in self._processed


class _Cal:
    """data_source 스텁 — 영업일 달력만(run_eod가 쓰는 표면)."""

    def __init__(self, bdays):
        self._b = set(bdays)

    def get_business_days(self, s, e):
        return [d for d in self._b if s <= d <= e]


def _store(tmp_path):
    return AutotradeStore(SettingsStore(tmp_path / "settings.json"))


def test_store_active_spec_set_get_clear(tmp_path):
    st = AutotradeStore(SettingsStore(tmp_path / "settings.json"))
    assert st.get_active_spec() is None
    spec = {"nodes": [], "edges": []}
    st.set_active_spec(spec)
    assert st.get_active_spec() == spec
    st.clear_active_spec()
    assert st.get_active_spec() is None


def test_set_active_spec_clears_stopped(tmp_path):
    # Q1: set_active_spec = 사용자 명시 재활성 → 트레이딩 중지 해제(전진 재개).
    st = AutotradeStore(SettingsStore(tmp_path / "settings.json"))
    assert st.get_stopped() is None
    st.set_stopped("KIS persistently down")
    s = st.get_stopped()
    assert s is not None and s["reason"] == "KIS persistently down"
    assert "at" in s
    st.set_active_spec({"nodes": [], "edges": []})
    assert st.get_stopped() is None  # 재활성으로 정지 해제


def test_status_derived_view(tmp_path):
    # 가동 중 = (활성 스펙 有 AND 중지 無) 파생. last_processed는 ledger 파생.
    st = AutotradeStore(SettingsStore(tmp_path / "settings.json"))
    assert st.status(_FakeLedger()) == {
        "active": False,
        "stopped": False,
        "stopped_reason": None,
        "last_processed_trade_day": None,
        "has_active_spec": False,
    }
    st.set_active_spec({"nodes": [], "edges": []})
    s = st.status(_FakeLedger(date(2026, 5, 20)))
    assert s["active"] is True and s["has_active_spec"] is True
    assert s["last_processed_trade_day"] == "2026-05-20"  # ISO 직렬화
    st.set_stopped("boom")
    s = st.status(_FakeLedger(date(2026, 5, 20)))
    assert s["active"] is False and s["stopped"] is True
    assert s["stopped_reason"] == "boom"


def test_run_eod_noop_when_no_active_spec(tmp_path):
    calls: list = []
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40),
        store=_store(tmp_path),
        ledger=_FakeLedger(),
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: calls.append(1),
    )
    assert out == "no_active_spec"
    assert calls == []  # 활성 스펙 없으면 아무것도 실행 안 함


def test_run_eod_noop_when_stopped(tmp_path):
    # Q1: 트레이딩 중지 상태면 예약 발화도 아무것도 안 함(재활성 전까지).
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    st.set_stopped("KIS persistently down")
    calls: list = []
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40),
        store=st,
        ledger=_FakeLedger(),
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: calls.append(1),
    )
    assert out == "stopped"
    assert calls == []


def test_run_eod_noop_on_non_business_day(tmp_path):
    # 영업일 가드 — 주말·공휴일(KIS 달력에 없음)은 skip.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    calls: list = []
    out = run_eod(
        now=datetime(2026, 5, 23, 15, 40),  # 토요일 — 달력에 없음
        store=st,
        ledger=_FakeLedger(),
        data_source=_Cal([date(2026, 5, 22)]),  # 금요일만 영업일
        trade_client=object(),
        run_pipeline=lambda *a, **k: calls.append(1),
    )
    assert out == "not_business_day"
    assert calls == []


def test_run_eod_noop_when_trade_day_already_processed(tmp_path):
    # S3 멱등과 통일 — 오늘 이미 처리됐으면 재실행 안 함(catch-up 멱등).
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    calls: list = []
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40),
        store=st,
        ledger=_FakeLedger(processed={date(2026, 5, 20)}),
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: calls.append(1),
    )
    assert out == "already_processed"
    assert calls == []


def test_run_eod_runs_active_spec_when_eligible(tmp_path):
    # 활성·미중지·영업일·미처리 → 활성 스펙을 오늘 기준으로 실행.
    st = _store(tmp_path)
    spec = {
        "nodes": [{"id": "x", "type": "trade", "params": {"mode": "실테스트"}}],
        "edges": [],
    }
    st.set_active_spec(spec)
    cap: dict = {}

    def fake_run(s, *, reference_time, data_source, trade_client, ledger):
        cap.update(
            spec=s, rt=reference_time, ds=data_source,
            tc=trade_client, led=ledger,
        )

    led = _FakeLedger()  # 미처리
    ds = _Cal([date(2026, 5, 20)])
    tc = object()
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40), store=st, ledger=led,
        data_source=ds, trade_client=tc, run_pipeline=fake_run,
    )
    assert out == "ran"
    assert cap["spec"] == spec
    assert cap["rt"] == date(2026, 5, 20)            # reference_time=today
    assert cap["ds"] is ds and cap["tc"] is tc and cap["led"] is led


def test_run_eod_stops_on_first_failed_run_without_reraise(tmp_path):
    # Q1: 시도+raise → 즉시 전역 중지, 재raise 안 함(표면화). 같은 날
    # 재호출도 무한재시도 아님 — 중지 상태라 no-op. 사용자 재활성까지.
    st = _store(tmp_path)
    st.set_active_spec(
        {"nodes": [{"id": "x", "type": "trade",
                    "params": {"mode": "실테스트"}}], "edges": []}
    )

    def boom(*a, **k):
        raise RuntimeError("KIS persistently down")

    led = _FakeLedger()
    ds = _Cal([date(2026, 5, 20)])
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40), store=st, ledger=led,
        data_source=ds, trade_client=object(), run_pipeline=boom,
    )
    assert out == "stopped_on_error"  # 재raise 안 함
    s = st.get_stopped()
    assert s is not None and "KIS persistently down" in s["reason"]

    # 같은 날 재호출 → 중지라 no-op (무한재시도·다음날 자동진행 0)
    out2 = run_eod(
        now=datetime(2026, 5, 20, 16, 0), store=st, ledger=led,
        data_source=ds, trade_client=object(), run_pipeline=boom,
    )
    assert out2 == "stopped"


def test_eod_tick_composes_run_eod(tmp_path):
    # cron·기동 catch-up이 호출하는 얇은 셸 — app 자원으로 run_eod 조립.
    out = eod_tick(
        settings=SettingsStore(tmp_path / "settings.json"),
        ledger=_FakeLedger(),
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "no_active_spec"  # 빈 store → run_eod 무활성 경로 도달
