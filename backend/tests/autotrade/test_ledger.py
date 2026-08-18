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


def test_recent_orders_empty_then_most_recent_first_with_limit(tmp_path):
    # S5 "최근 주문 시도" 패널 출처 — 기록 역순(최근 먼저)·limit·필드.
    # 거부도 보임(submit_status) = Q1 거부 가시성.
    led = PaperLedger(tmp_path / "swing-trader.db")
    assert led.recent_orders() == []
    led.record_order(date(2026, 5, 18), "005930", "buy", 1, "A", "submitted")
    led.record_order(date(2026, 5, 19), "000660", "sell", 2, "B", "rejected")
    led.record_order(date(2026, 5, 20), "035420", "buy", 3, "C", "submitted")

    rows = led.recent_orders(limit=2)
    assert len(rows) == 2  # limit
    assert rows[0]["ticker"] == "035420"  # 최근 먼저(기록 역순)
    assert rows[1]["ticker"] == "000660" and rows[1]["side"] == "sell"
    assert rows[1]["submit_status"] == "rejected"  # 거부 가시
    assert set(rows[0]) >= {
        "trade_date", "ticker", "side", "ordered_qty",
        "kis_order_no", "submit_status", "recorded_at",
    }
    assert rows[0]["trade_date"] == "2026-05-20"  # ISO 문자열
    assert rows[0]["ordered_qty"] == 3


def test_last_processed_trade_day_none_then_latest(tmp_path):
    # S4 자동매매 상태가 "마지막 처리 거래일"을 S3 원장에서 파생 — 중복
    # 저장 없이 가장 최근 처리 거래일을 돌려준다(없으면 None).
    led = PaperLedger(tmp_path / "swing-trader.db")
    assert led.last_processed_trade_day() is None
    led.mark_trade_day_processed(date(2026, 5, 18))
    led.mark_trade_day_processed(date(2026, 5, 20))
    led.mark_trade_day_processed(date(2026, 5, 19))
    assert led.last_processed_trade_day() == date(2026, 5, 20)


def test_orders_for_day_returns_that_days_intents_in_order(tmp_path):
    # 무인 EOD 결과 요약(제출/거부 건수)의 출처 — 별도 카운터를 만들지
    # 않고 원장이 이미 가진 진실을 그날치만 잘라 준다.
    led = PaperLedger(tmp_path / "swing-trader.db")
    assert led.orders_for_day(date(2026, 5, 20)) == []
    led.record_order(date(2026, 5, 19), "000660", "sell", 2, "B", "rejected")
    led.record_order(date(2026, 5, 20), "005930", "buy", 1, "A", "submitted")
    led.record_order(date(2026, 5, 20), "035420", "buy", 3, "", "rejected")

    rows = led.orders_for_day(date(2026, 5, 20))
    assert [r["ticker"] for r in rows] == ["005930", "035420"]  # 기록 순
    assert [r["submit_status"] for r in rows] == ["submitted", "rejected"]
    assert rows[0]["ordered_qty"] == 1 and rows[1]["kis_order_no"] == ""
