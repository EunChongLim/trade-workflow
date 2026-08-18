"""원장은 전역 한 벌 (이슈 15 D항).

이슈 14가 발굴 기록 DB를 사용자별로 가를 때 `.cache/swing-trader.db`를 통째로
복사했다 — 같은 파일에 자동매매 원장이 동거해서 **옮기면** 사라졌기 때문이다.
그 결과 원장 테이블이 양쪽에 남았는데, 읽는 쪽은 `main.py`가 전역 경로로 만든
`PaperLedger` 하나뿐이다. 사본은 아무도 읽지 않는 유령 진실이라 걷어낸다.

여기서 못 박는 것:
  - 사본 정리는 **개수 검증을 통과했을 때만** 일어난다(유실 0건이 전제).
  - 발굴 기록 테이블은 사본에 그대로 남는다(그건 분석 평면이다).
  - 스케줄러·API가 보는 원장은 전역 하나다.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from swing_trader.autotrade.ledger import LEDGER_TABLES, PaperLedger
from swing_trader.autotrade.scheduler import AutotradeStore, run_eod
from swing_trader.settings import SettingsStore
from swing_trader.user_data import (
    UserStoreRegistry,
    migrate_global_to_owner,
    prune_ledger_tables,
    user_root,
)


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }


def _count(db: Path, table: str) -> int:
    with sqlite3.connect(db) as conn:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _seed_global(db: Path, *, orders: int = 3) -> PaperLedger:
    """전역 DB에 원장 몇 건 + 발굴 기록 테이블 하나."""
    ledger = PaperLedger(db)
    for i in range(orders):
        ledger.record_order(date(2026, 6, 1 + i), "005930", "buy", 1, f"K{i}", "ok")
    ledger.mark_trade_day_processed(date(2026, 6, 1))
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE discovery_record (ticker TEXT)")
        conn.execute("INSERT INTO discovery_record VALUES ('005930')")
    return ledger


# ── prune_ledger_tables 단위 ────────────────────────────────────────────────


def test_prune_drops_ledger_tables_and_keeps_discovery(tmp_path):
    global_db = tmp_path / "swing-trader.db"
    _seed_global(global_db)
    user_db = tmp_path / "users" / "owner" / "swing-trader.db"
    user_db.parent.mkdir(parents=True)
    user_db.write_bytes(global_db.read_bytes())

    dropped = prune_ledger_tables(user_db, global_db)

    assert dropped == {"paper_order_intent": 3, "processed_trade_day": 1}
    assert _tables(user_db) & set(LEDGER_TABLES) == set()
    assert "discovery_record" in _tables(user_db)
    # 전역은 손대지 않는다 — 진실은 그쪽이다.
    assert _count(global_db, "paper_order_intent") == 3


def test_prune_is_idempotent(tmp_path):
    global_db = tmp_path / "swing-trader.db"
    _seed_global(global_db)
    user_db = tmp_path / "u.db"
    user_db.write_bytes(global_db.read_bytes())

    assert prune_ledger_tables(user_db, global_db)
    assert prune_ledger_tables(user_db, global_db) == {}


def test_prune_refuses_when_the_copy_has_rows_the_global_lacks(tmp_path):
    """사본에만 있는 기록이 있으면 **아무것도 지우지 않는다** — 조용한 유실 금지."""
    global_db = tmp_path / "swing-trader.db"
    _seed_global(global_db, orders=1)
    user_db = tmp_path / "u.db"
    user_db.write_bytes(global_db.read_bytes())
    PaperLedger(user_db).record_order(
        date(2026, 7, 9), "000660", "buy", 1, "ONLY-HERE", "ok"
    )

    assert prune_ledger_tables(user_db, global_db) == {}
    assert _count(user_db, "paper_order_intent") == 2


def test_prune_refuses_when_there_is_no_global_ledger(tmp_path):
    user_db = tmp_path / "u.db"
    _seed_global(user_db)
    assert prune_ledger_tables(user_db, tmp_path / "missing.db") == {}
    assert _count(user_db, "paper_order_intent") == 3


def test_prune_is_a_noop_on_a_db_without_ledger_tables(tmp_path):
    user_db = tmp_path / "u.db"
    with sqlite3.connect(user_db) as conn:
        conn.execute("CREATE TABLE discovery_record (ticker TEXT)")
    assert prune_ledger_tables(user_db, tmp_path / "g.db") == {}
    assert "discovery_record" in _tables(user_db)


def test_prune_is_a_noop_when_the_user_db_does_not_exist(tmp_path):
    assert prune_ledger_tables(tmp_path / "nope.db", tmp_path / "g.db") == {}


# ── 이관 경로 ───────────────────────────────────────────────────────────────


def test_migration_leaves_the_ledger_only_in_the_global_db(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    _seed_global(cache / "swing-trader.db")

    migrate_global_to_owner(cache, "owner1")

    user_db = user_root(cache, "owner1") / "swing-trader.db"
    assert user_db.is_file(), "발굴 기록 사본 자체는 남아야 한다"
    assert _tables(user_db) & set(LEDGER_TABLES) == set()
    assert "discovery_record" in _tables(user_db)
    # 소유자의 실제 원장은 전역에 그대로 — 개수까지 확인한다.
    assert _count(cache / "swing-trader.db", "paper_order_intent") == 3
    assert _count(cache / "swing-trader.db", "processed_trade_day") == 1


def test_registry_repairs_an_already_migrated_install(tmp_path):
    """마커가 있어 이관이 돌지 않는 기존 설치본도 정리된다.

    이관 안쪽에만 정리를 두면 이미 이관을 마친 사용자는 영원히 두 벌을 갖는다.
    """
    cache = tmp_path / "cache"
    cache.mkdir()
    _seed_global(cache / "swing-trader.db")
    migrate_global_to_owner(cache, "owner1")
    # 이관 이전 상태(원장이 딸려 간 사본)를 손으로 재현 — 정리 코드 이전의 설치본.
    user_db = user_root(cache, "owner1") / "swing-trader.db"
    user_db.write_bytes((cache / "swing-trader.db").read_bytes())
    assert _tables(user_db) & set(LEDGER_TABLES)

    UserStoreRegistry(cache, scratch_root=tmp_path / "scratch").for_user(
        "owner1", is_owner=True
    )

    assert _tables(user_db) & set(LEDGER_TABLES) == set()
    assert _count(cache / "swing-trader.db", "paper_order_intent") == 3


# ── 읽는 쪽이 전역 하나인지 ─────────────────────────────────────────────────


def test_scheduler_runs_the_pipeline_with_the_one_ledger_it_was_given(tmp_path):
    """`run_eod`는 자기가 받은 원장을 그대로 실행기에 넘긴다 — 파생 사본 0."""
    global_db = tmp_path / "swing-trader.db"
    ledger = _seed_global(global_db)
    settings = SettingsStore(tmp_path / "settings.json")
    store = AutotradeStore(settings)
    store.set_active_spec({"nodes": [], "edges": []})
    seen: dict = {}

    def _spy(spec, *, reference_time, data_source, trade_client, ledger):
        seen["ledger"] = ledger

    outcome = run_eod(
        now=__import__("datetime").datetime(2026, 6, 2, 15, 40),
        store=store,
        ledger=ledger,
        data_source=SimpleNamespace(
            get_business_days=lambda s, e: [date(2026, 6, 2)]
        ),
        trade_client=object(),
        run_pipeline=_spy,
    )

    assert outcome == "ran"
    assert seen["ledger"] is ledger
    assert seen["ledger"]._db_path == global_db


def test_ledger_dependency_never_goes_through_user_stores():
    """`get_ledger`는 앱 전역 상태를 읽는다 — 사용자별 해석 층을 타지 않는다."""
    from swing_trader.dependencies import get_ledger

    sentinel = object()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ledger=sentinel)))
    assert get_ledger(request) is sentinel


def test_user_stores_expose_a_discovery_db_that_is_not_the_ledger(tmp_path):
    stores = UserStoreRegistry(
        tmp_path / "cache", scratch_root=tmp_path / "scratch"
    ).for_user("someone")
    assert stores.discovery_db_path != tmp_path / "cache" / "swing-trader.db"
