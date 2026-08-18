"""무인 EOD 실행 결과 알림 (감사 P0 #6) — chat_id 해석·발화 조건·포맷.

결정적: 텔레그램 전송은 monkeypatch로 가로챈다. 네트워크 0.
"""

from __future__ import annotations

from datetime import date

from swing_trader.autotrade import report as rp
from swing_trader.autotrade.report import (
    ENV_CHAT_ID,
    SETTING_KEY_CHAT_ID,
    EodOutcome,
    format_report,
    notify_eod,
    resolve_chat_id,
    should_notify,
)
from swing_trader.settings import SettingsStore

_DAY = date(2026, 5, 20)


class _Boom:
    def get(self, *a, **k):
        raise RuntimeError("settings down")


def _sent(monkeypatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def fake_send(chat_id, text):
        calls.append((chat_id, text))
        return True

    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message", fake_send
    )
    return calls


def test_chat_id_prefers_settings_over_env(tmp_path, monkeypatch):
    st = SettingsStore(tmp_path / "settings.json")
    monkeypatch.setenv(ENV_CHAT_ID, "env-chat")
    assert resolve_chat_id(st) == "env-chat"  # 설정 비었으면 env 폴백
    st.set(SETTING_KEY_CHAT_ID, "  owner-chat  ")
    assert resolve_chat_id(st) == "owner-chat"  # 설정이 항상 이긴다


def test_chat_id_none_when_nowhere(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_CHAT_ID, raising=False)
    assert resolve_chat_id(SettingsStore(tmp_path / "settings.json")) is None
    assert resolve_chat_id(None) is None


def test_chat_id_survives_broken_settings(monkeypatch):
    # 알림 조회 실패가 트레이딩 틱을 깨선 안 된다.
    monkeypatch.setenv(ENV_CHAT_ID, "env-chat")
    assert resolve_chat_id(_Boom()) == "env-chat"


def test_should_notify_covers_failures_and_rejections():
    for r in ("ran", "stopped_on_error", "tick_failed"):
        assert should_notify(EodOutcome(trade_day=_DAY, result=r)) is True
    # 정상적인 무동작은 로그만 — 재기동마다 알림이 울리면 사고가 묻힌다.
    for r in ("no_active_spec", "not_business_day", "already_processed",
              "before_eod"):
        assert should_notify(EodOutcome(trade_day=_DAY, result=r)) is False
    # 단, 거부·차단이 있으면 무슨 결과든 알린다.
    assert should_notify(
        EodOutcome(trade_day=_DAY, result="before_eod", rejected=1)
    ) is True
    assert should_notify(
        EodOutcome(trade_day=_DAY, result="before_eod", blocked=("매수 A 1주",))
    ) is True


def test_format_report_includes_counts_and_blocked_reason():
    text = format_report(
        EodOutcome(
            trade_day=_DAY,
            result="ran",
            submitted=1,
            rejected=2,
            blocked=("매수 005930 3주",),
        )
    )
    assert "2026-05-20" in text and "실행함" in text
    assert "주문 시도 3건" in text and "제출 1" in text and "거부 2" in text
    assert "장 시간 밖" in text and "매수 005930 3주" in text
    assert "15:30" in text  # 왜 막혔는지가 메시지 안에 있다


def test_format_report_surfaces_stop_reason():
    text = format_report(
        EodOutcome(trade_day=_DAY, result="stopped_on_error",
                   error="KIS persistently down")
    )
    assert "자동매매 중지" in text and "KIS persistently down" in text


def test_notify_eod_sends_once_to_resolved_chat(tmp_path, monkeypatch):
    calls = _sent(monkeypatch)
    st = SettingsStore(tmp_path / "settings.json")
    st.set(SETTING_KEY_CHAT_ID, "owner-chat")
    assert notify_eod(st, EodOutcome(trade_day=_DAY, result="ran")) is True
    assert len(calls) == 1 and calls[0][0] == "owner-chat"


def test_notify_eod_silent_without_chat_id(tmp_path, monkeypatch):
    calls = _sent(monkeypatch)
    monkeypatch.delenv(ENV_CHAT_ID, raising=False)
    st = SettingsStore(tmp_path / "settings.json")
    assert notify_eod(st, EodOutcome(trade_day=_DAY, result="ran")) is False
    assert calls == []  # 미설정은 조용히 건너뛴다(로그에는 남는다)


def test_notify_eod_skips_quiet_noops(tmp_path, monkeypatch):
    calls = _sent(monkeypatch)
    st = SettingsStore(tmp_path / "settings.json")
    st.set(SETTING_KEY_CHAT_ID, "owner-chat")
    notify_eod(st, EodOutcome(trade_day=_DAY, result="not_business_day"))
    assert calls == []


def test_notify_eod_never_raises(tmp_path, monkeypatch):
    st = SettingsStore(tmp_path / "settings.json")
    st.set(SETTING_KEY_CHAT_ID, "owner-chat")

    def boom(chat_id, text):
        raise RuntimeError("telegram exploded")

    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message", boom
    )
    assert notify_eod(st, EodOutcome(trade_day=_DAY, result="ran")) is False


def test_module_exposes_stable_keys():
    assert rp.SETTING_KEY_CHAT_ID == "autotrade_notify_chat_id"
    assert rp.ENV_CHAT_ID == "TELEGRAM_NOTIFY_CHAT_ID"


def test_stopped_state_alerts_on_cron_but_not_on_every_restart():
    # 중지 상태는 사용자 조치가 필요하니 정규 실행에서 하루 1회 상기시킨다.
    # 기동 catch-up까지 울리면 재기동마다 같은 문구가 반복돼 사고 알림이 묻는다.
    assert should_notify(
        EodOutcome(trade_day=_DAY, result="stopped", trigger="cron")
    ) is True
    assert should_notify(
        EodOutcome(trade_day=_DAY, result="stopped", trigger="startup-catchup")
    ) is False
