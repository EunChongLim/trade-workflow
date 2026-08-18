"""무인 EOD 실행 결과 알림 (감사 P0 #6) — chat_id 해석·발화 조건·포맷.

결정적: 텔레그램 전송은 monkeypatch로 가로챈다. 네트워크 0.
"""

from __future__ import annotations

from datetime import date

import pytest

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


def test_format_report_reports_planned_intents():
    # 발굴/발주 분리 후 발굴 잡의 정상 산출물은 **적재한 의도 수**다.
    text = format_report(
        EodOutcome(trade_day=_DAY, result="ran", planned=2, expired=1)
    )
    assert "2026-05-20" in text and "실행함" in text
    assert "의도 2건" in text and "개장" in text  # 언제 집행되는지가 문구에
    assert "만료" in text and "1건" in text


def test_format_report_flags_orders_from_discovery_job_as_anomaly():
    # 발굴 잡은 발주하지 않는다 — submitted/rejected/blocked가 0이 아니면
    # 그건 배선 버그이고, 숫자로 조용히 넘기지 않고 경고로 표면화해야 한다.
    text = format_report(
        EodOutcome(
            trade_day=_DAY,
            result="ran",
            submitted=1,
            rejected=2,
            blocked=("매수 005930 3주",),
        )
    )
    assert "제출 1" in text and "거부 2" in text
    assert "발굴 잡이 주문을 냈습니다" in text
    assert "장 시간 밖" in text and "매수 005930 3주" in text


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


# ── 발주 잡 알림 — 발굴과 **다른 사건**이라 서식·발화 조건이 따로다 ──


def _exec(**kw):
    from swing_trader.autotrade.execute import ExecutionOutcome

    kw.setdefault("trade_day", _DAY)
    kw.setdefault("result", "ran")
    return ExecutionOutcome(**kw)


def test_execution_notify_is_quiet_when_nothing_to_execute():
    # 매일 아침 "집행할 것 없음"이 울리면 정작 사고 알림이 묻힌다.
    from swing_trader.autotrade.report import should_notify_execution

    assert should_notify_execution(_exec(result="nothing_pending")) is False
    assert should_notify_execution(_exec(result="not_business_day")) is False
    assert should_notify_execution(_exec(result="outside_session")) is False


def test_execution_notify_fires_on_any_intent_touched_or_failure():
    from swing_trader.autotrade.report import should_notify_execution

    assert should_notify_execution(_exec(submitted=1)) is True
    assert should_notify_execution(
        _exec(result="nothing_pending", expired=1)
    ) is True
    assert should_notify_execution(_exec(result="tick_failed")) is True
    # 의도는 쌓이는데 계좌엔 아무것도 안 나가는 상태 = 조용하면 안 되는 실패
    assert should_notify_execution(_exec(result="no_trade_client")) is True


def test_format_execution_report_separates_the_two_events():
    from swing_trader.autotrade.report import format_execution_report

    text = format_execution_report(
        _exec(submitted=1, rejected=1, expired=2, skipped=1,
              details=("제출 buy 005930 2주 (시가 100000 재계산)",))
    )
    assert "발주" in text and "발굴" not in text  # 다른 사건
    assert "2026-05-20" in text
    assert "제출 1" in text and "거부 1" in text
    assert "만료 2" in text and "건너뜀 1" in text
    assert "005930" in text  # 무엇이 나갔는지가 문구 안에


def test_notify_execution_sends_once_to_resolved_chat(tmp_path, monkeypatch):
    from swing_trader.autotrade.report import notify_execution

    calls = _sent(monkeypatch)
    st = SettingsStore(tmp_path / "settings.json")
    st.set(SETTING_KEY_CHAT_ID, "owner-chat")
    assert notify_execution(st, _exec(submitted=1)) is True
    assert len(calls) == 1 and calls[0][0] == "owner-chat"
    assert "발주" in calls[0][1]


def test_notify_execution_never_raises(tmp_path, monkeypatch):
    # 알림 실패가 발주 틱을 깨뜨리는 것은 본말전도다.
    from swing_trader.autotrade.report import notify_execution

    def boom(chat_id, text):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(
        "swing_trader.nodes.library.notify.send_telegram_message", boom
    )
    st = SettingsStore(tmp_path / "settings.json")
    st.set(SETTING_KEY_CHAT_ID, "owner-chat")
    assert notify_execution(st, _exec(submitted=1)) is False


# ── chat_id 정규화·출처 (이슈 D) ─────────────────────────────────────────────
#
# 설정 UI가 생기면서 "저장 시점에 형식을 막는다"가 새 규약이 됐다. 틀린 값을
# 받아 두면 사고 당일 텔레그램 400으로야 알게 되는데, 그때는 이미 알림이 없다.


def test_normalize_chat_id_accepts_the_two_real_shapes():
    from swing_trader.autotrade.report import normalize_chat_id

    assert normalize_chat_id("  123456789  ") == "123456789"
    assert normalize_chat_id("-1001234567890") == "-1001234567890"
    assert normalize_chat_id("@my_channel") == "@my_channel"


def test_normalize_chat_id_empty_means_notifications_off():
    from swing_trader.autotrade.report import normalize_chat_id

    # 되돌릴 길이 없으면 한 번 켠 알림을 화면에서 끌 수 없다 — 빈 값은 정상.
    assert normalize_chat_id("") == ""
    assert normalize_chat_id("   ") == ""
    assert normalize_chat_id(None) == ""


@pytest.mark.parametrize(
    "bad", ["abc", "12 34", "@ab", "@bad-name", "123abc", "+8210", "12345678901234567890" * 3]
)
def test_normalize_chat_id_rejects_junk(bad):
    from swing_trader.autotrade.report import normalize_chat_id

    with pytest.raises(ValueError):
        normalize_chat_id(bad)


def test_setting_and_env_sources_are_separately_readable(tmp_path, monkeypatch):
    """화면이 "왜 저기로 가지?"를 답하려면 승자만이 아니라 **양쪽**을 알아야 한다."""
    from swing_trader.autotrade.report import env_chat_id, setting_chat_id

    st = SettingsStore(tmp_path / "settings.json")
    monkeypatch.setenv(ENV_CHAT_ID, "env-777")
    assert (setting_chat_id(st), env_chat_id()) == ("", "env-777")
    st.set(SETTING_KEY_CHAT_ID, " 42 ")
    assert (setting_chat_id(st), env_chat_id()) == ("42", "env-777")
    assert resolve_chat_id(st) == "42"  # 설정이 정본


def test_setting_chat_id_survives_broken_store():
    from swing_trader.autotrade.report import setting_chat_id

    assert setting_chat_id(_Boom()) == ""
    assert setting_chat_id(None) == ""
