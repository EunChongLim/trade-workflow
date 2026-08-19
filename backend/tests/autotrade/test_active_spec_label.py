"""활성 스펙의 **이름** — 라벨은 저장하되, 판정에는 절대 참여시키지 않는다.

무인 운영에서 폰으로 알림을 받으면 "어느 전략이 낸 주문인가"에 답할 수 있어야
한다. 그 답이 지금까지 어디에도 없었다(활성화 API가 캔버스 키를 안 받았다).

여기서 못 박는 계약은 셋이다.

1. **본문이 진실, 이름은 라벨.** 무인 데몬이 실행하는 것은 활성화 시점에
   저장된 스펙 본문이다. 이름을 본문에 섞지 않으므로 판정 경로는 이름을
   볼 수조차 없다.
2. **이름은 본문보다 오래 살지 않는다.** 스펙을 갈아 끼우거나 해제하면
   라벨도 함께 간다 — 옛 이름이 새 본문 위에 남는 것이 최악이다.
3. **이름 없음은 정상이다.** 이 필드가 생기기 전에 활성화된 스펙과 저장하지
   않은 초안 캔버스는 이름이 없고, 그것을 지어내지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from swing_trader.autotrade.scheduler import AutotradeStore
from swing_trader.settings import SettingsStore

_SPEC = {"nodes": [{"id": "tr", "type": "trade", "params": {}}], "edges": []}
_OTHER_SPEC = {"nodes": [], "edges": []}


@pytest.fixture
def store(tmp_path: Path) -> AutotradeStore:
    return AutotradeStore(SettingsStore(tmp_path / "settings.json"))


def test_activation_records_the_canvas_key_and_when(store):
    at = datetime(2026, 8, 19, 7, 5, tzinfo=timezone.utc)
    store.set_active_spec(_SPEC, canvas_key="user/jeonhwang-v1", at=at)

    label = store.get_active_spec_label()
    assert label["key"] == "user/jeonhwang-v1"
    assert label["activated_at"] == at.isoformat()


def test_the_name_never_enters_the_spec_body(store):
    """실행 경로가 읽는 것은 본문 하나다 — 거기에 이름이 섞이면 안 된다."""
    store.set_active_spec(_SPEC, canvas_key="user/jeonhwang-v1")

    assert store.get_active_spec() == _SPEC


def test_activating_without_a_key_leaves_no_name(store):
    """저장하지 않은 초안 캔버스에는 이름이 없다 — 지어내지 않는다."""
    store.set_active_spec(_SPEC)

    assert store.get_active_spec_label() is None
    assert store.get_active_spec() is not None  # 스펙이 없는 것과 다르다


def test_a_blank_key_is_nameless_not_an_empty_name(store):
    store.set_active_spec(_SPEC, canvas_key="   ")

    assert store.get_active_spec_label() is None


def test_replacing_the_spec_replaces_its_name(store):
    store.set_active_spec(_SPEC, canvas_key="user/old")
    store.set_active_spec(_OTHER_SPEC, canvas_key="user/new")

    assert store.get_active_spec_label()["key"] == "user/new"


def test_a_new_spec_without_a_key_does_not_inherit_the_old_name(store):
    """옛 이름이 새 본문 위에 남으면 이름이 아무 관계없는 스펙을 가리킨다."""
    store.set_active_spec(_SPEC, canvas_key="user/old")
    store.set_active_spec(_OTHER_SPEC)

    assert store.get_active_spec_label() is None


def test_clearing_the_active_spec_clears_its_name(store):
    store.set_active_spec(_SPEC, canvas_key="user/jeonhwang-v1")
    store.clear_active_spec()

    assert store.get_active_spec_label() is None
    assert store.status(_NoLedger())["active_spec_key"] is None


def test_a_spec_activated_before_names_existed_is_nameless_not_broken(tmp_path):
    """마이그레이션을 강요하지 않는다 — 이미 도는 스펙은 그대로 돈다."""
    settings = SettingsStore(tmp_path / "settings.json")
    # 옛 버전이 남긴 상태: 본문만 있고 라벨 키는 아예 없다.
    settings.set("active_autotrade_spec", _SPEC)
    store = AutotradeStore(settings)

    assert store.get_active_spec() == _SPEC  # 계속 돈다
    assert store.get_active_spec_label() is None  # 이름만 모른다
    assert store.status(_NoLedger())["has_active_spec"] is True
    assert store.status(_NoLedger())["active_spec_key"] is None


def test_a_corrupt_label_is_nameless_not_a_crash(tmp_path):
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("active_autotrade_spec", _SPEC)
    settings.set("active_autotrade_spec_label", "이름표가 아니라 문자열")
    assert AutotradeStore(settings).get_active_spec_label() is None

    settings.set("active_autotrade_spec_label", {"activated_at": "2026-08-19"})
    assert AutotradeStore(settings).get_active_spec_label() is None


def test_status_reports_the_name_alongside_the_spec(store):
    at = datetime(2026, 8, 19, 7, 5, tzinfo=timezone.utc)
    store.set_active_spec(_SPEC, canvas_key="user/jeonhwang-v1", at=at)

    status = store.status(_NoLedger())
    assert status["active_spec_key"] == "user/jeonhwang-v1"
    assert status["active_spec_activated_at"] == at.isoformat()


class _NoLedger:
    def last_processed_trade_day(self):
        return None
