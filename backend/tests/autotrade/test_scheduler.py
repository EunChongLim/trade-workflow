"""S4 EOD 스케줄러 — AutotradeStore + run_eod 단위 테스트.

결정적: 주입 now/fake calendar/fake ledger/real SettingsStore(tmp)/fake
run_pipeline. APScheduler·실시간 비의존 (ADR 0005 개정 2026-05-20 S4).
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from swing_trader.autotrade.scheduler import AutotradeStore, eod_tick, run_eod
from swing_trader.data_sources.errors import DataSourceError
from swing_trader.settings import SettingsStore


class _FakeLedger:
    def __init__(self, last=None, processed=(), open_intents=()):
        self._last = last
        self._processed = set(processed)
        # 발굴/발주 분리 — 미집행 의도와 만료 청소(ADR 0005 개정 2026-08-18).
        self._open = [dict(r) for r in open_intents]
        self.expired_before: list = []

    def open_intents(self):
        return [dict(r) for r in self._open]

    def expire_open_intents(self, before):
        self.expired_before.append(before)
        keep = [
            r for r in self._open
            if r["trade_date"] >= before.isoformat()
        ]
        n = len(self._open) - len(keep)
        self._open = keep
        return n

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
        # 라벨(활성화한 캔버스 이름·시각) — 스펙이 없으니 둘 다 null.
        "active_spec_key": None,
        "active_spec_activated_at": None,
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


# ─── 기동 catch-up 시각 가드 (감사 P0 #3) ────────────────────────────


def test_run_eod_skips_before_eod_time(tmp_path):
    # 오전 재기동 = 미완성 일봉으로 그날을 확정해 버리는 경로. EOD 시각
    # 전이면 아무것도 하지 않는다 — 정규 15:40 실행이 그대로 담당한다.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    calls: list = []
    out = run_eod(
        now=datetime(2026, 5, 20, 10, 0),
        store=st,
        ledger=_FakeLedger(),
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: calls.append(1),
    )
    assert out == "before_eod"
    assert calls == []


def test_before_eod_guard_precedes_business_day_lookup(tmp_path):
    # 영업일 조회보다 **앞**이어야 한다 — 오전 조회가 "오늘 없음"을 캐시에
    # 굳혀 그날 EOD를 통째로 없애는 경로(감사 3-3)를 아예 만들지 않는다.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})

    class _CountingCal(_Cal):
        def __init__(self, bdays):
            super().__init__(bdays)
            self.calls = 0

        def get_business_days(self, s, e):
            self.calls += 1
            return super().get_business_days(s, e)

    cal = _CountingCal([date(2026, 5, 20)])
    run_eod(
        now=datetime(2026, 5, 20, 9, 30), store=st, ledger=_FakeLedger(),
        data_source=cal, trade_client=object(),
        run_pipeline=lambda *a, **k: None,
    )
    assert cal.calls == 0  # 달력을 아예 묻지 않았다


def test_run_eod_runs_at_exact_eod_minute_and_after(tmp_path):
    # 경계: 15:40 정각(cron 발화) 통과, 15:39는 차단, 16:00(마감 후 재기동)
    # 은 catch-up으로 통과.
    for hh, mm, expected in [(15, 39, "before_eod"), (15, 40, "ran"),
                             (16, 0, "ran")]:
        st = _store(tmp_path / f"{hh}{mm}")
        st.set_active_spec({"nodes": [], "edges": []})
        out = run_eod(
            now=datetime(2026, 5, 20, hh, mm), store=st,
            ledger=_FakeLedger(), data_source=_Cal([date(2026, 5, 20)]),
            trade_client=object(), run_pipeline=lambda *a, **k: None,
        )
        assert out == expected, (hh, mm)


def test_run_eod_time_guard_uses_kst_for_aware_now(tmp_path):
    # UTC 06:50 = KST 15:50 → 통과. tz-aware 입력도 KST 벽시계로 판정.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    out = run_eod(
        now=datetime(2026, 5, 20, 6, 50, tzinfo=timezone.utc), store=st,
        ledger=_FakeLedger(), data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(), run_pipeline=lambda *a, **k: None,
    )
    assert out == "ran"


# ─── eod_tick 결과 표면화 (감사 P0 #6·#7) ───────────────────────────


class _CountingLedger(_FakeLedger):
    """orders_for_day를 갖춘 원장 스텁 — 실행 후 집계 출처."""

    def __init__(self, rows=(), **kw):
        super().__init__(**kw)
        self.rows = list(rows)

    def orders_for_day(self, d):
        return [r for r in self.rows if r["trade_date"] == d.isoformat()]


def _capture_notify(monkeypatch):
    seen: list = []
    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.notify_eod",
        lambda settings, outcome: seen.append(outcome) or True,
    )
    return seen


def test_eod_tick_reports_order_counts_from_ledger(tmp_path, monkeypatch):
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    led = _CountingLedger()

    def fake_pipeline(*a, **k):
        # 실행 중 원장에 주문 의도가 쌓이는 것을 흉내낸다.
        led.rows.extend(
            [
                {"trade_date": "2026-05-20", "submit_status": "submitted"},
                {"trade_date": "2026-05-20", "submit_status": "rejected"},
            ]
        )

    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", fake_pipeline
    )
    out = eod_tick(
        settings=settings, ledger=led, data_source=_Cal([date(2026, 5, 20)]),
        trade_client=None, now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "ran"
    assert len(seen) == 1
    o = seen[0]
    assert o.result == "ran" and o.submitted == 1 and o.rejected == 1
    assert o.trade_day == date(2026, 5, 20)


def test_eod_tick_counts_only_this_run(tmp_path, monkeypatch):
    # 같은 날 캔버스 수동 실행이 남긴 기존 행은 이번 실행 집계에서 빠진다.
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    led = _CountingLedger(
        rows=[{"trade_date": "2026-05-20", "submit_status": "submitted"}]
    )
    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline",
        lambda *a, **k: led.rows.append(
            {"trade_date": "2026-05-20", "submit_status": "rejected"}
        ),
    )
    eod_tick(
        settings=settings, ledger=led, data_source=_Cal([date(2026, 5, 20)]),
        trade_client=None, now=datetime(2026, 5, 20, 15, 40),
    )
    assert seen[0].submitted == 0 and seen[0].rejected == 1


def test_eod_tick_surfaces_blocked_orders(tmp_path, monkeypatch):
    # 장 시간 밖 발주는 가드가 로컬에서 막고, 그 사실이 결과 요약에 실린다.
    #
    # **시각 독립**: 판정도 가드도 주입한 15:40만 본다. 예전에는 가드가
    # 벽시계를 봐서 이 테스트가 09:00~15:30 사이에 돌면 붉어졌다 —
    # 실행 시각에 따라 결과가 달라지는 것 자체가 테스트 결함이었다.
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})

    def fake_pipeline(spec, *, reference_time, data_source, trade_client,
                      ledger):
        try:
            trade_client.order_cash_buy("005930", 3)
        except Exception:
            pass  # trade 노드와 동일 — 거부는 원장에 남기고 계속 간다

    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", fake_pipeline
    )
    out = eod_tick(
        settings=settings, ledger=_CountingLedger(),
        data_source=_Cal([date(2026, 5, 20)]), trade_client=object(),
        now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "ran"
    assert seen[0].blocked == ("매수 005930 3주",)


def test_eod_tick_guard_reads_the_tick_moment_not_the_wall_clock(
    tmp_path, monkeypatch
):
    # 회귀 — 거래 경로의 시각 어긋남: 틱이 계산한 moment와 가드가 보는 시각이
    # 갈리면 "15:40으로 판정 → 가드는 장중이라 통과"(또는 그 반대)가 난다.
    # 가드가 남기는 거부 사유에 **주입한 15:40**이 실려야 한다 — 지금 몇 시든.
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    reasons: list[str] = []

    def fake_pipeline(spec, *, reference_time, data_source, trade_client,
                      ledger):
        try:
            trade_client.order_cash_buy("005930", 3)
        except DataSourceError as e:
            reasons.append(str(e))

    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", fake_pipeline
    )
    eod_tick(
        settings=settings, ledger=_CountingLedger(),
        data_source=_Cal([date(2026, 5, 20)]), trade_client=object(),
        now=datetime(2026, 5, 20, 15, 40),
    )
    assert reasons, "가드가 발동하지 않았다 — 벽시계를 보고 있다"
    assert "15:40 KST" in reasons[0]
    assert seen[0].blocked == ("매수 005930 3주",)


def test_eod_tick_surfaces_stop_reason(tmp_path, monkeypatch):
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})

    def boom(*a, **k):
        raise RuntimeError("KIS persistently down")

    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", boom
    )
    out = eod_tick(
        settings=settings, ledger=_CountingLedger(),
        data_source=_Cal([date(2026, 5, 20)]), trade_client=None,
        now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "stopped_on_error"
    assert "KIS persistently down" in seen[0].error


def test_eod_tick_surfaces_eligibility_stage_failure(tmp_path, monkeypatch):
    # 감사 2-4: 영업일 조회가 죽으면 예외가 run_eod를 뚫고 나가 APScheduler가
    # 조용히 삼켰다. 이제 tick이 잡아 결과로 표면화한다.
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})

    class _DeadCal:
        def get_business_days(self, s, e):
            raise RuntimeError("KIS calendar down")

    out = eod_tick(
        settings=settings, ledger=_CountingLedger(), data_source=_DeadCal(),
        trade_client=None, now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "tick_failed"
    assert "KIS calendar down" in seen[0].error


# ── 발굴/발주 분리 (ADR 0005 개정 2026-08-18) ──


def test_default_run_pipeline_defers_orders():
    """발굴 잡의 파이프라인 실행은 **주문을 내지 않는 실행**이어야 한다.

    이 한 줄(defer_orders=True)이 두 가드의 모순을 푼다 — 15:40 발굴은
    확정 일봉을 얻고, 발주는 익일 정규장 안에서 따로 난다.
    """
    from swing_trader.autotrade.scheduler import default_run_pipeline

    seen: list = []

    class _Pipe:
        def __init__(self, spec):
            pass

        def run(self, ctx):
            seen.append(ctx)

    import swing_trader.nodes as nodes_mod

    orig = nodes_mod.Pipeline
    nodes_mod.Pipeline = _Pipe
    try:
        default_run_pipeline(
            {"nodes": [], "edges": []},
            reference_time=date(2026, 5, 20),
            data_source=None,
            trade_client=None,
            ledger=None,
        )
    finally:
        nodes_mod.Pipeline = orig

    assert len(seen) == 1
    assert seen[0].defer_orders is True


def test_run_eod_expires_stale_intents_before_judging(tmp_path):
    # 새 EOD 판정이 나왔다 = 옛 의도가 쓰였어야 할 세션이 지났다. 청소를
    # 판정 *전에* 해야 has_open_intent dedup이 오늘의 판정을 막지 않는다.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    led = _FakeLedger(
        open_intents=[{"trade_date": "2026-05-19", "ticker": "005930"}]
    )
    order: list = []
    out = run_eod(
        now=datetime(2026, 5, 20, 15, 40),
        store=st,
        ledger=led,
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: order.append("run"),
    )
    assert out == "ran"
    assert led.expired_before == [date(2026, 5, 20)]
    assert order == ["run"]  # 청소가 먼저, 판정이 나중
    assert led.open_intents() == []


def test_run_eod_does_not_expire_when_not_eligible(tmp_path):
    # 자격 없는 실행(EOD 시각 전·비영업일·중지)은 원장을 건드리지 않는다 —
    # 오전 재기동 한 번이 어제 의도를 날려 그날 발주를 없애면 안 된다.
    st = _store(tmp_path)
    st.set_active_spec({"nodes": [], "edges": []})
    led = _FakeLedger(
        open_intents=[{"trade_date": "2026-05-19", "ticker": "005930"}]
    )
    out = run_eod(
        now=datetime(2026, 5, 20, 10, 0),  # EOD 시각 전
        store=st,
        ledger=led,
        data_source=_Cal([date(2026, 5, 20)]),
        trade_client=object(),
        run_pipeline=lambda *a, **k: None,
    )
    assert out == "before_eod"
    assert led.expired_before == []
    assert len(led.open_intents()) == 1


def test_eod_tick_reports_planned_and_expired_counts(tmp_path, monkeypatch):
    seen = _capture_notify(monkeypatch)
    settings = SettingsStore(tmp_path / "settings.json")
    AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    led = _CountingLedger(
        open_intents=[
            {"trade_date": "2026-05-19", "ticker": "005930"},
            {"trade_date": "2026-05-19", "ticker": "000660"},
        ]
    )

    def _plan(spec, **kw):
        led.rows.append(
            {"trade_date": "2026-05-20", "ticker": "035420",
             "submit_status": "pending"}
        )

    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", _plan
    )
    out = eod_tick(
        settings=settings, ledger=led, data_source=_Cal([date(2026, 5, 20)]),
        trade_client=None, now=datetime(2026, 5, 20, 15, 40),
    )
    assert out == "ran"
    (outcome,) = seen
    assert outcome.planned == 1  # 적재한 의도
    assert outcome.expired == 2  # 청소한 묵은 의도
    assert outcome.submitted == 0 and outcome.rejected == 0  # 발주 0건
