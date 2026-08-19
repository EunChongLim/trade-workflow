"""무인 잡 → 조종석 갱신 — **계좌를 본 날에만** 스냅샷을 찍는다.

여기서 지키는 균형이 이 작업의 설계 그 자체다.

- 상황판은 사용자가 앱을 열 때 KIS를 때리지 않는다(자동 트리거 금지).
- 그렇다고 사용자가 매번 [지금 조회]를 눌러야만 값이 있는 것도 아니다 —
  잡이 **어차피 잔고를 조회하는 날**에는 그 김에 스냅샷이 갱신된다.
- 무동작으로 끝난 틱(활성 스펙 없음·EOD 시각 전·기동 catch-up)은 계좌를
  보지 않았으므로 **아무것도 찍지 않는다**. 여기서 찍으면 "앱을 띄우면
  KIS 호출이 딸려 온다"가 스케줄러 쪽에서 되살아난다.
"""

from __future__ import annotations

from datetime import date, datetime

from swing_trader.autotrade.execute import ExecutionOutcome
from swing_trader.autotrade.report import EodOutcome
from swing_trader.autotrade.scheduler import AutotradeStore, eod_tick
from swing_trader.cockpit.hooks import alert_level
from swing_trader.cockpit.store import CockpitStore

from .conftest import FakeDataSource, FakeTradeClient


class _Calendar(FakeDataSource):
    def __init__(self, days, **kw):
        super().__init__(**kw)
        self._days = set(days)

    def get_business_days(self, start, end):
        return [d for d in self._days if start <= d <= end]


class _Ledger:
    def __init__(self):
        self.rows: list = []

    def open_intents(self):
        return []

    def expire_open_intents(self, before):
        return 0

    def orders_for_day(self, d):
        return []

    def is_trade_day_processed(self, d):
        return False

    def last_processed_trade_day(self):
        return None

    def recent_orders(self, limit=20):
        return []


NOW = datetime(2026, 8, 19, 15, 40)
DAY = date(2026, 8, 19)


def _run_tick(settings, monkeypatch, *, trade_client, spec=True):
    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.notify_eod", lambda s, o: True
    )
    monkeypatch.setattr(
        "swing_trader.autotrade.scheduler.default_run_pipeline", lambda *a, **k: None
    )
    if spec:
        AutotradeStore(settings).set_active_spec({"nodes": [], "edges": []})
    return eod_tick(
        settings=settings,
        ledger=_Ledger(),
        data_source=_Calendar([DAY], closes={}, names={}),
        trade_client=trade_client,
        now=NOW,
    )


def test_a_discovery_run_leaves_a_fresh_snapshot(settings, monkeypatch):
    client = FakeTradeClient(held=[])
    assert _run_tick(settings, monkeypatch, trade_client=client) == "ran"
    snapshot = CockpitStore(settings).get_snapshot()
    assert snapshot is not None
    assert snapshot["account"]["cash"] == 9_500_000.0


def test_a_no_op_tick_does_not_touch_the_account(settings, monkeypatch):
    """활성 스펙이 없으면 잡은 계좌를 보지 않는다 — 조종석도 조회하지 않는다."""
    from .conftest import ExplodingTradeClient

    result = _run_tick(
        settings, monkeypatch, trade_client=ExplodingTradeClient(), spec=False
    )
    assert result == "no_active_spec"
    assert CockpitStore(settings).get_snapshot() is None


def test_a_no_op_tick_leaves_no_alert(settings, monkeypatch):
    """무동작까지 알리면 정작 사고 알림이 묻힌다 — 텔레그램과 같은 판정."""
    _run_tick(settings, monkeypatch, trade_client=None, spec=False)
    assert CockpitStore(settings).alerts() == []


def test_a_real_run_is_recorded_as_an_alert(settings, monkeypatch):
    _run_tick(settings, monkeypatch, trade_client=FakeTradeClient(held=[]))
    alerts = CockpitStore(settings).alerts()
    assert len(alerts) == 1
    assert alerts[0]["level"] == "info"
    assert "발굴" in alerts[0]["message"]


def test_a_broken_cockpit_never_breaks_the_trading_tick(settings, monkeypatch):
    """관측 장치가 트레이딩을 깨뜨리는 것은 본말전도다."""
    monkeypatch.setattr(
        "swing_trader.cockpit.read_model.build_snapshot",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert _run_tick(settings, monkeypatch, trade_client=FakeTradeClient()) == "ran"
    # 갱신은 실제로 실패했다(스냅샷 없음) — 그런데도 틱은 완주했다.
    assert CockpitStore(settings).get_snapshot() is None


def test_alert_levels_separate_action_needed_from_routine():
    assert alert_level(EodOutcome(trade_day=DAY, result="ran")) == "info"
    assert alert_level(EodOutcome(trade_day=DAY, result="stopped")) == "warn"
    assert alert_level(EodOutcome(trade_day=DAY, result="ran", rejected=1)) == "warn"
    assert alert_level(EodOutcome(trade_day=DAY, result="tick_failed")) == "error"
    assert (
        alert_level(ExecutionOutcome(trade_day=DAY, result="no_trade_client")) == "error"
    )
    assert alert_level(ExecutionOutcome(trade_day=DAY, result="ran", expired=1)) == "warn"


def test_alerts_are_capped(settings):
    from swing_trader.cockpit.store import MAX_ALERTS

    store = CockpitStore(settings)
    for i in range(MAX_ALERTS + 5):
        store.add_alert("info", f"m{i}")
    kept = store.alerts(MAX_ALERTS + 10)
    assert len(kept) == MAX_ALERTS
    assert kept[0]["message"] == f"m{MAX_ALERTS + 4}"  # 새 것이 앞
