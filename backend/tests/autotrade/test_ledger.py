"""PaperLedger 단위 테스트 (Phase 2 S3).

로컬 원장 = 진실 아님 — 주문 의도·처리한 거래일만 담는 로컬 SQLite
(ADR 0005 개정 2026-05-19 S3 / CONTEXT '로컬 원장'). 결정적: tmp sqlite.
"""

from __future__ import annotations

from datetime import date

from swing_trader.autotrade.ledger import PaperLedger


def test_records_order_intent_then_was_ordered_true(tmp_path):
    ledger = PaperLedger(tmp_path / "swing-trader.db")

    # 미기록 (거래일,종목)은 아직 주문 안 한 것
    assert ledger.was_ordered(date(2026, 5, 19), "005930") is False

    ledger.record_order(
        date(2026, 5, 19), "005930", "buy", 2, "0009999999", "submitted"
    )

    assert ledger.was_ordered(date(2026, 5, 19), "005930") is True
    # 다른 거래일/종목은 영향 없음 ((거래일,종목) 단위)
    assert ledger.was_ordered(date(2026, 5, 20), "005930") is False
    assert ledger.was_ordered(date(2026, 5, 19), "000660") is False


def test_record_order_is_idempotent_on_same_trade_date_ticker(tmp_path):
    # crash 후 재실행이 같은 (거래일,종목)을 다시 기록해도 예외 없이 멱등
    # (정정성은 dedup; 재기록은 무해해야 함 — ADR 0005 개정 S3).
    ledger = PaperLedger(tmp_path / "swing-trader.db")
    ledger.record_order(
        date(2026, 5, 19), "005930", "buy", 2, "0009999999", "submitted"
    )
    ledger.record_order(
        date(2026, 5, 19), "005930", "buy", 2, "0009999999", "submitted"
    )
    assert ledger.was_ordered(date(2026, 5, 19), "005930") is True


def test_new_instance_on_same_db_sees_prior_records(tmp_path):
    # 재기동 자가치유의 토대 — 크래시 후 완전히 새 PaperLedger 인스턴스가
    # 같은 .db 파일의 이전 주문 의도를 본다 (ADR 0005 개정 S3).
    db = tmp_path / "swing-trader.db"
    PaperLedger(db).record_order(
        date(2026, 5, 19), "005930", "buy", 2, "0009999999", "submitted"
    )
    reborn = PaperLedger(db)
    assert reborn.was_ordered(date(2026, 5, 19), "005930") is True


def test_trade_day_marker_unset_then_set_and_persists(tmp_path):
    # 처리한 거래일 마커 — 안전장치 아님(Q4), 끝까지 완주 후 기록·관측용.
    db = tmp_path / "swing-trader.db"
    ledger = PaperLedger(db)
    d = date(2026, 5, 19)
    assert ledger.is_trade_day_processed(d) is False
    ledger.mark_trade_day_processed(d)
    assert ledger.is_trade_day_processed(d) is True
    assert ledger.is_trade_day_processed(date(2026, 5, 20)) is False
    # 재기동도 마커 유지
    assert PaperLedger(db).is_trade_day_processed(d) is True


def test_mark_trade_day_processed_is_idempotent(tmp_path):
    # 완주 실행이 둘 이상 같은 거래일을 마킹해도(중복 트리거) 예외 없이 멱등.
    ledger = PaperLedger(tmp_path / "swing-trader.db")
    d = date(2026, 5, 19)
    ledger.mark_trade_day_processed(d)
    ledger.mark_trade_day_processed(d)
    assert ledger.is_trade_day_processed(d) is True


def test_last_processed_trade_day_none_then_latest(tmp_path):
    # S4 자동매매 상태가 "마지막 처리 거래일"을 S3 원장에서 파생 — 중복
    # 저장 없이 가장 최근 처리 거래일을 돌려준다(없으면 None).
    led = PaperLedger(tmp_path / "swing-trader.db")
    assert led.last_processed_trade_day() is None
    led.mark_trade_day_processed(date(2026, 5, 18))
    led.mark_trade_day_processed(date(2026, 5, 20))
    led.mark_trade_day_processed(date(2026, 5, 19))
    assert led.last_processed_trade_day() == date(2026, 5, 20)
