"""PaperLedger — 로컬 원장 (Phase 2 S3, ADR 0005 개정 2026-05-19 S3).

진실이 아니다 — 주문 *의도*와 처리한 거래일만 담는 로컬 SQLite. 포지션·
현금·체결가는 담지 않는다(포지션 진실원본 = KIS ``inquire_balance`` 단독).
기존 persist.py와 동일한 ``.cache/swing-trader.db`` 파일을 쓰되 테이블만
분리한다(stdlib sqlite3, 동일 컨벤션).
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


class PaperLedger:
    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS paper_order_intent ("
                "trade_date TEXT NOT NULL, ticker TEXT NOT NULL, "
                "side TEXT NOT NULL, ordered_qty INTEGER NOT NULL, "
                "kis_order_no TEXT, submit_status TEXT NOT NULL, "
                "recorded_at TEXT NOT NULL, "
                "PRIMARY KEY (trade_date, ticker))"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS processed_trade_day ("
                "trade_date TEXT PRIMARY KEY, completed_at TEXT NOT NULL)"
            )

    def was_ordered(self, trade_date: date, ticker: str) -> bool:
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                "SELECT 1 FROM paper_order_intent "
                "WHERE trade_date = ? AND ticker = ?",
                (trade_date.isoformat(), ticker),
            )
            return cur.fetchone() is not None

    def record_order(
        self,
        trade_date: date,
        ticker: str,
        side: str,
        qty: int,
        kis_order_no: str,
        submit_status: str,
    ) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO paper_order_intent "
                "(trade_date, ticker, side, ordered_qty, kis_order_no, "
                "submit_status, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    trade_date.isoformat(),
                    ticker,
                    side,
                    qty,
                    kis_order_no,
                    submit_status,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def is_trade_day_processed(self, trade_date: date) -> bool:
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                "SELECT 1 FROM processed_trade_day WHERE trade_date = ?",
                (trade_date.isoformat(),),
            )
            return cur.fetchone() is not None

    def recent_orders(self, limit: int = 20) -> list[dict[str, Any]]:
        """최근 주문 의도 N건 (기록 역순). S5 "최근 주문 시도" 패널 출처 —
        거부 포함(submit_status)이라 거부 가시성 보존. rowid DESC = 삽입
        역순(단일 writer EOD라 연대순), 타임스탬프 충돌 무관·결정적."""
        cols = (
            "trade_date, ticker, side, ordered_qty, "
            "kis_order_no, submit_status, recorded_at"
        )
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                f"SELECT {cols} FROM paper_order_intent "
                "ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        keys = cols.replace(" ", "").split(",")
        return [dict(zip(keys, r)) for r in rows]

    def last_processed_trade_day(self) -> date | None:
        """가장 최근 처리한 거래일(없으면 None). S4 자동매매 상태가 이를
        파생 — "마지막 처리 거래일"을 별도 저장하지 않는다(중복 진실 금지).
        ISO date 문자열은 사전식=연대순이라 MAX가 곧 최신."""
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT MAX(trade_date) FROM processed_trade_day"
            ).fetchone()
        return date.fromisoformat(row[0]) if row and row[0] else None

    def mark_trade_day_processed(self, trade_date: date) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO processed_trade_day "
                "(trade_date, completed_at) VALUES (?, ?)",
                (
                    trade_date.isoformat(),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
