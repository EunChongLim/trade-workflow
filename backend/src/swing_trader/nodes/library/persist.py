"""Persist Output 노드 — 발굴 결과를 SQLite에 시점별 누적 (REPLACE upsert).

table_name마다 별도 테이블 생성. 가변 컬럼(score_*, filter_* 등)은 JSON으로
직렬화하여 `extra` 컬럼에 저장 — 노드별 컬럼 구성이 달라도 스키마 안정.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pandas as pd
from pydantic import Field

from ..base import ExecutionContext, OutputNode, ParamsBase
from ..errors import NodeContractError

_DEFAULT_DB_PATH = ".cache/swing-trader.db"
_RESERVED_COLUMNS = {"ticker", "name", "reference_date"}
_SAFE_TABLE_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class DiscoveryPersistParams(ParamsBase):
    table_name: str = Field(
        min_length=1,
        description="저장할 테이블 이름 (영문/숫자/_).",
    )
    db_path: str = Field(
        default=_DEFAULT_DB_PATH,
        description="SQLite DB 파일 경로 (상대/절대).",
    )


class DiscoveryPersistOutputNode(OutputNode):
    """발굴 결과를 SQLite(.cache/swing-trader.db)에 시점별로 누적 기록하는 Output.

    ``table_name`` 테이블에 ``(reference_date, ticker)`` 기준 upsert — 같은 시점
    재실행 시 최신화된다. score_*/filter_* 등 가변 컬럼은 JSON으로 보존. 매일
    발굴 이력을 쌓아 시점별 추적·복기에 사용. 입력은 그대로 passthrough.
    """

    type_name = "discovery_persist"
    display_name = "발굴 기록 DB"
    Params = DiscoveryPersistParams

    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None:
        params: DiscoveryPersistParams = self.params  # type: ignore[assignment]
        table = params.table_name
        if not _SAFE_TABLE_NAME.match(table):
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    f"table_name must match [a-zA-Z_][a-zA-Z0-9_]*, "
                    f"got {table!r}"
                ),
            )

        db_path = Path(params.db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        ref_date = context.now().isoformat()

        with sqlite3.connect(db_path) as conn:
            conn.execute(
                f'CREATE TABLE IF NOT EXISTS "{table}" ('
                "reference_date TEXT NOT NULL, "
                "ticker TEXT NOT NULL, "
                "name TEXT, "
                "extra TEXT, "
                "PRIMARY KEY (reference_date, ticker)"
                ")"
            )
            rows_to_insert = []
            for row in df.to_dict(orient="records"):
                ticker = row.get("ticker")
                if ticker is None:
                    continue
                name = row.get("name")
                extra = {
                    k: _coerce_json_value(v)
                    for k, v in row.items()
                    if k not in _RESERVED_COLUMNS
                }
                rows_to_insert.append(
                    (
                        ref_date,
                        str(ticker),
                        None if name is None else str(name),
                        json.dumps(extra, ensure_ascii=False),
                    )
                )
            if rows_to_insert:
                conn.executemany(
                    f'INSERT OR REPLACE INTO "{table}" '
                    "(reference_date, ticker, name, extra) VALUES (?, ?, ?, ?)",
                    rows_to_insert,
                )


def _coerce_json_value(v):
    """numpy/pandas 스칼라를 JSON 직렬화 가능한 native 타입으로 변환."""
    if v is None:
        return None
    if isinstance(v, (int, float, str, bool)):
        return v
    if isinstance(v, (list, tuple, dict)):
        return v
    # pandas Timestamp / numpy 등
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalar
        try:
            return v.item()
        except Exception:
            pass
    return str(v)
