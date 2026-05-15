"""DiscoveryPersistOutputNode 단위 테스트 — SQLite 저장.

Phase 1 완성 작업 단위 1: 발굴 결과를 SQLite에 시점별 누적 (REPLACE upsert).
각 ticker 행에서 reserved 컬럼(ticker/name) 외 컬럼들은 `extra` JSON으로 직렬화.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.persist import (
    DiscoveryPersistOutputNode,
    DiscoveryPersistParams,
)


# ─────────────────────────────────────────────────────────────────────
# 메타데이터 + 파라미터
# ─────────────────────────────────────────────────────────────────────


def test_metadata():
    assert DiscoveryPersistOutputNode.type_name == "discovery_persist"
    assert DiscoveryPersistOutputNode.category == NodeCategory.OUTPUT
    assert DiscoveryPersistOutputNode.display_name


def test_params_table_name_required():
    with pytest.raises(Exception):
        DiscoveryPersistParams(db_path="x.db")  # type: ignore[call-arg]


def test_params_rejects_unsafe_table_name():
    # 노드 실행 시 검증 (Params에서 안 함 — Pipeline.validate 단계가 아니라 _emit에서 잡음)
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="bad; DROP TABLE x;")
    )
    df = pd.DataFrame([{"ticker": "005930"}])
    ctx = ExecutionContext(reference_time=date(2024, 12, 26))
    with pytest.raises(NodeContractError, match="table_name"):
        node.run([df], ctx)


# ─────────────────────────────────────────────────────────────────────
# 핵심 동작
# ─────────────────────────────────────────────────────────────────────


def _select_all(db_path: Path, table: str) -> list[dict]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(f'SELECT * FROM "{table}"')]


def test_first_run_creates_table_and_inserts_rows(tmp_path: Path):
    db_path = tmp_path / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    df = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자", "score_volume": 87.5},
            {"ticker": "000660", "name": "SK하이닉스", "score_volume": 73.2},
        ]
    )
    ctx = ExecutionContext(reference_time=date(2024, 12, 26))
    node.run([df], ctx)

    rows = _select_all(db_path, "picks")
    assert len(rows) == 2
    by_ticker = {r["ticker"]: r for r in rows}
    assert by_ticker["005930"]["name"] == "삼성전자"
    assert by_ticker["005930"]["reference_date"] == "2024-12-26"
    extra = json.loads(by_ticker["005930"]["extra"])
    assert extra["score_volume"] == 87.5


def test_replace_upsert_on_same_key(tmp_path: Path):
    db_path = tmp_path / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    ctx = ExecutionContext(reference_time=date(2024, 12, 26))

    # 첫 실행
    node.run(
        [pd.DataFrame([{"ticker": "005930", "name": "삼성전자", "score": 50.0}])],
        ctx,
    )
    # 같은 (reference_date, ticker) 다시 실행 — score 값만 다름
    node.run(
        [pd.DataFrame([{"ticker": "005930", "name": "삼성전자", "score": 99.0}])],
        ctx,
    )

    rows = _select_all(db_path, "picks")
    assert len(rows) == 1
    assert json.loads(rows[0]["extra"])["score"] == 99.0


def test_different_reference_dates_accumulate(tmp_path: Path):
    db_path = tmp_path / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])

    node.run([df], ExecutionContext(reference_time=date(2024, 12, 26)))
    node.run([df], ExecutionContext(reference_time=date(2024, 12, 27)))

    rows = _select_all(db_path, "picks")
    assert len(rows) == 2
    assert {r["reference_date"] for r in rows} == {"2024-12-26", "2024-12-27"}


def test_table_name_isolates_data(tmp_path: Path):
    """다른 table_name은 다른 테이블 — 데이터 섞임 없음."""
    db_path = tmp_path / "swing.db"
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    ctx = ExecutionContext(reference_time=date(2024, 12, 26))

    DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="strategy_a", db_path=str(db_path))
    ).run([df], ctx)
    DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="strategy_b", db_path=str(db_path))
    ).run([df], ctx)

    assert len(_select_all(db_path, "strategy_a")) == 1
    assert len(_select_all(db_path, "strategy_b")) == 1


def test_passthrough_returns_input_unchanged(tmp_path: Path):
    """Output 베이스 invariant — _emit 후 입력 DataFrame을 그대로 반환."""
    db_path = tmp_path / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성전자", "score": 50.0}])
    ctx = ExecutionContext(reference_time=date(2024, 12, 26))
    out = node.run([df], ctx)
    pd.testing.assert_frame_equal(out, df)


def test_creates_parent_directory_if_missing(tmp_path: Path):
    """db_path의 부모 디렉토리가 없으면 자동 생성."""
    db_path = tmp_path / "nested" / "deep" / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성"}])
    node.run([df], ExecutionContext(reference_time=date(2024, 12, 26)))
    assert db_path.exists()


def test_node_is_registered_in_library():
    from swing_trader.nodes.library import ALL_LIBRARY_NODES

    assert DiscoveryPersistOutputNode in ALL_LIBRARY_NODES


def test_empty_input_creates_table_but_no_rows(tmp_path: Path):
    db_path = tmp_path / "swing.db"
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path=str(db_path))
    )
    df = pd.DataFrame(columns=["ticker", "name"])
    node.run([df], ExecutionContext(reference_time=date(2024, 12, 26)))
    rows = _select_all(db_path, "picks")
    assert len(rows) == 0
