"""UserStoreRegistry — 인스턴스 수명과 락이 갈리지 않는다는 계약 (이슈 14 A항).

스토어들이 전부 `threading.Lock`을 들고 있다. 같은 사용자에게 인스턴스가 둘이면
락이 갈라져 원자적 쓰기 보장이 사라지고, `RunHistory`는 in-memory ring buffer까지
갈린다("방금 돌린 백테스트가 목록에 없다"). 그래서 **사용자당 정확히 1묶음**이
이 모듈의 계약이고, 여기가 그것을 못 박는다.
"""

from __future__ import annotations

import threading

import pytest

from swing_trader.user_data import (
    MIGRATION_MARKER,
    UserStoreRegistry,
    user_root,
    validate_user_id,
)


@pytest.fixture
def registry(tmp_path):
    return UserStoreRegistry(tmp_path / "cache", scratch_root=tmp_path / "scratch")


def test_same_user_always_gets_the_same_instances(registry):
    a = registry.for_user("alice")
    b = registry.for_user("alice")
    assert a is b
    assert a.workspaces is b.workspaces
    assert a.run_history is b.run_history
    assert a.settings is b.settings
    assert a.broker is b.broker
    assert a.active_runs is b.active_runs


def test_different_users_get_different_instances_and_roots(registry):
    a = registry.for_user("alice")
    b = registry.for_user("bob")
    assert a is not b
    assert a.root != b.root
    assert a.workspaces is not b.workspaces
    assert a.run_history is not b.run_history


def test_concurrent_first_access_does_not_split_the_instance(registry):
    """같은 사용자의 동시 첫 요청 2건이 인스턴스를 둘로 만들면 락이 갈린다."""
    seen: list = []
    barrier = threading.Barrier(8)

    def grab() -> None:
        barrier.wait()
        seen.append(registry.for_user("alice"))

    threads = [threading.Thread(target=grab) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({id(s) for s in seen}) == 1


def test_run_history_ring_is_shared_across_accesses(registry, tmp_path):
    from swing_trader.nodes.pipeline import PipelineResult, PipelineSpec

    spec = PipelineSpec.model_validate({"nodes": [], "edges": []})
    registry.for_user("alice").run_history.record(
        spec, PipelineResult(node_results={}, terminal_node_ids=[]), workspace="draft"
    )
    # 두 번째 해석에서도 같은 ring을 본다(인스턴스가 갈렸다면 비어 있다)
    assert len(registry.for_user("alice").run_history.list_for("draft")) == 1


# ── 경로 안전 ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["../etc", "a/b", "AB", "ab", "", "a" * 33, "-abc", "a b"])
def test_unsafe_user_ids_are_rejected(registry, bad):
    with pytest.raises(ValueError):
        registry.for_user(bad)


def test_valid_ids_match_the_issue_13_contract():
    for good in ("abc", "a-b_c", "testowner", "0" * 32):
        assert validate_user_id(good) == good


def test_root_is_under_the_users_directory(tmp_path):
    assert user_root(tmp_path, "alice") == tmp_path / "users" / "alice"


# ── 소유자 첫 접근 시 이관 (이슈 14 B항 배선) ──────────────────────────────


def test_owner_first_access_runs_the_migration_before_building_stores(tmp_path):
    """이관이 스토어 조립보다 늦으면 소유자는 재시작 전까지 빈 이력을 본다."""
    cache = tmp_path / "cache"
    (cache / "workspaces" / "user").mkdir(parents=True)
    (cache / "workspaces" / "user" / "old.json").write_text(
        '{"namespace":"user","name":"old","spec":{"nodes":[],"edges":[]},'
        '"created_at":"2026-01-01T00:00:00+00:00",'
        '"updated_at":"2026-01-01T00:00:00+00:00"}',
        encoding="utf-8",
    )

    registry = UserStoreRegistry(cache, scratch_root=tmp_path / "scratch")
    stores = registry.for_user("testowner", is_owner=True)

    assert [m.name for m in stores.workspaces.list("user")] == ["old"]
    assert (stores.root / MIGRATION_MARKER).exists()


def test_member_access_never_triggers_the_migration(tmp_path):
    cache = tmp_path / "cache"
    (cache / "workspaces" / "user").mkdir(parents=True)
    (cache / "workspaces" / "user" / "old.json").write_text("{}", encoding="utf-8")

    registry = UserStoreRegistry(cache, scratch_root=tmp_path / "scratch")
    stores = registry.for_user("member1")

    assert not (stores.root / MIGRATION_MARKER).exists()
    assert (cache / "workspaces" / "user" / "old.json").exists()


def test_a_failing_migration_does_not_break_the_app(tmp_path, monkeypatch):
    """이관 실패로 앱 전체가 못 뜨면 안 된다 — 원본은 남고 로그로만 시끄럽다."""
    from swing_trader import user_data

    def boom(*_a, **_k):
        raise user_data.MigrationError("일부러 실패")

    monkeypatch.setattr(user_data, "migrate_global_to_owner", boom)
    registry = UserStoreRegistry(tmp_path / "cache", scratch_root=tmp_path / "scratch")
    stores = registry.for_user("testowner", is_owner=True)
    assert stores.workspaces.list("user") == []


# ── data_source 배선 (Task 4) ───────────────────────────────────────────────
#
# run_backtest(AI 실행기)는 UserStores.chat_manager가 만드는 BacktestRunner에
# data_source가 필요하다. main.py에서 레지스트리는 **import 시점**에 만들어져
# (위 이슈 14 A항과 같은 이유로 lifespan에 못 옮긴다) 그 시점엔
# `app.state.data_source`가 아직 없다(lifespan 안에서만 채워진다) — 그래서
# 생성자 인자만으로는 실제 배선이 안 되고, lifespan이 나중에 채워 넣을
# `set_data_source`가 따로 필요하다.


def _wired_backtest_runner(stores):
    """``stores._data_source``가 아니라 ``run_backtest``가 실제로 쓰는 값을 본다.

    사설 필드(``_data_source``)만 확인하면 ``UserStores._build_chat_manager``의
    ``if self._data_source is not None`` 배선이 깨져도(예: 조건을 실수로 뒤집어
    항상 ``None``을 넘기게 돼도) 테스트는 그대로 초록이다 — 그 회귀가 프로덕션에서
    내는 증상이 바로 "run_backtest"가 "이 세션에는 백테스트 실행기가 배선되지
    않았다"로 조용히 죽는 것이었다. 그래서 ``chat_manager`` 밑까지 실제로 내려가
    ``ChatToolService``가 쥔 실행기를 직접 본다.
    """
    return stores.chat_manager._adapter._tools._backtest_runner


def test_data_source_passed_at_construction_flows_to_user_stores(tmp_path):
    fake = object()
    registry = UserStoreRegistry(
        tmp_path / "cache", scratch_root=tmp_path / "scratch", data_source=fake
    )
    stores = registry.for_user("alice")
    assert stores._data_source is fake
    assert _wired_backtest_runner(stores) is not None


def test_set_data_source_updates_stores_created_afterward(tmp_path):
    """lifespan이 app.state.data_source를 늦게 채우는 순서 문제의 실제 해소."""
    registry = UserStoreRegistry(tmp_path / "cache", scratch_root=tmp_path / "scratch")
    fake = object()
    registry.set_data_source(fake)
    stores = registry.for_user("alice")
    assert stores._data_source is fake
    assert _wired_backtest_runner(stores) is not None


# ── active_runs 배선 (Task C1) ───────────────────────────────────────────────
#
# ChatToolService.run_backtest가 배경 스레드로 넘기는 진행·취소 상태는
# UserStores.active_runs 하나여야 한다 — REST(GET/POST /runs/active, 취소의
# 유일한 경로)와 챗 도구가 서로 다른 레지스트리를 보면, 채팅에서 시작한 런을
# REST가 "돈 적 없다"고 답하거나 취소가 다른 슬롯을 건드리는 사고가 난다.


def test_active_runs_is_eager_not_lazy_like_chat_manager(tmp_path):
    """chat_manager와 달리 active_runs는 __init__에서 즉시 만들어진다.

    AI 패널을 한 번도 안 켠 사용자도 GET /runs/active로 "돈 적 없다"를 답해야
    하는데, chat_manager의 지연 생성에 얹으면 그 접근 전엔 속성 자체가 없다.
    """
    registry = UserStoreRegistry(tmp_path / "cache", scratch_root=tmp_path / "scratch")
    stores = registry.for_user("alice")
    assert stores.active_runs.snapshot() is None  # 예외 없이 바로 접근 가능


def test_chat_manager_shares_the_same_active_runs_instance(tmp_path):
    """chat_manager가 조립하는 ChatToolService가 같은 active_runs를 받는다."""
    fake = object()
    registry = UserStoreRegistry(
        tmp_path / "cache", scratch_root=tmp_path / "scratch", data_source=fake
    )
    stores = registry.for_user("alice")
    tools = stores.chat_manager._adapter._tools
    assert tools._active_runs is stores.active_runs
