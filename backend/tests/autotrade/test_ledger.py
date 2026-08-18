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


# ── 발굴/발주 분리: 의도 생애주기 (ADR 0005 개정 2026-08-18) ──


def test_pending_intent_is_open_and_not_a_submitted_order(tmp_path):
    # 발굴 잡이 적재한 의도는 "낸 주문"이 아니다 — 원장이 둘을 구분해야
    # 화면·알림이 "냈다"와 "내기로 했다"를 섞지 않는다.
    led = PaperLedger(tmp_path / "swing-trader.db")
    d = date(2026, 5, 19)
    led.record_pending_intent(
        d, "005930", "buy", 2, reason="", plan_price=70000.0,
        size_multiplier=1.0, max_positions=5, commission_pct=0.00015,
    )
    (row,) = led.open_intents()
    assert row["submit_status"] == "pending"
    assert row["ticker"] == "005930" and row["ordered_qty"] == 2
    assert row["plan_price"] == 70000.0 and row["max_positions"] == 5
    assert row["executed_date"] is None
    # (거래일, 종목) 멱등은 의도 단계에도 그대로 적용된다
    assert led.was_ordered(d, "005930") is True
    assert led.has_open_intent("005930") is True
    assert led.has_open_intent("000660") is False


def test_claim_intent_succeeds_once_then_never_again(tmp_path):
    # **일 경계를 넘는 멱등성의 실체** — 발주 잡이 두 번 돌아도(cron + 기동
    # catch-up) 같은 의도를 두 번 집행할 수 없다.
    led = PaperLedger(tmp_path / "swing-trader.db")
    d = date(2026, 5, 19)
    led.record_pending_intent(d, "005930", "buy", 2)
    assert led.claim_intent(d, "005930") is True
    assert led.claim_intent(d, "005930") is False  # 두 번째는 0행
    # 선점된 행은 pending이 아니지만 아직 미집행이라 만료 청소 대상이다
    assert [r["submit_status"] for r in led.open_intents()] == ["sending"]
    assert led.has_open_intent("005930") is True


def test_finalize_intent_closes_row_with_execution_day(tmp_path):
    # 의도일(D)과 집행일(D+1)이 다르다는 사실이 원장에 남아야 사후에
    # "언제 판단했고 언제 나갔나"를 재구성할 수 있다.
    led = PaperLedger(tmp_path / "swing-trader.db")
    d, exec_day = date(2026, 5, 19), date(2026, 5, 20)
    led.record_pending_intent(d, "005930", "buy", 2)
    led.claim_intent(d, "005930")
    led.finalize_intent(
        d, "005930", status="submitted", kis_order_no="0009999999",
        qty=3, executed_date=exec_day,
    )
    assert led.open_intents() == []
    assert led.has_open_intent("005930") is False
    (row,) = led.orders_for_day(d)
    assert row["submit_status"] == "submitted"
    assert row["kis_order_no"] == "0009999999"
    assert row["ordered_qty"] == 3  # 발주 시 재계산된 수량으로 갱신


def test_expire_open_intents_closes_only_older_days(tmp_path):
    # 새 EOD 판정이 나왔다 = 옛 의도가 쓰였어야 할 세션이 지났다.
    led = PaperLedger(tmp_path / "swing-trader.db")
    led.record_pending_intent(date(2026, 5, 18), "005930", "buy", 1)
    led.record_pending_intent(date(2026, 5, 19), "000660", "sell", 2)
    led.claim_intent(date(2026, 5, 18), "005930")  # sending에 멈춘 행도 대상

    assert led.expire_open_intents(date(2026, 5, 19)) == 1
    assert [r["ticker"] for r in led.open_intents()] == ["000660"]
    assert led.orders_for_day(date(2026, 5, 18))[0]["submit_status"] == "expired"
    # 재호출은 0건 — 종결된 행은 다시 닫히지 않는다
    assert led.expire_open_intents(date(2026, 5, 19)) == 0


def test_open_intents_ignores_pre_split_rows_backward_compat(tmp_path):
    # 하위호환: 발굴/발주 융합 시절의 행(submitted/rejected)은 전부 종결
    # 상태라 발주 잡의 집행 대상에 잡히지 않는다.
    db = tmp_path / "swing-trader.db"
    led = PaperLedger(db)
    led.record_order(date(2026, 5, 18), "005930", "buy", 1, "A", "submitted")
    led.record_order(date(2026, 5, 18), "000660", "sell", 2, "", "rejected")
    assert PaperLedger(db).open_intents() == []
    assert led.has_open_intent("005930") is False
    assert led.expire_open_intents(date(2026, 5, 20)) == 0


def test_migration_widens_existing_legacy_table_in_place(tmp_path):
    # 분리 이전 스키마로 만들어진 실제 원장 파일을 열어도 예외 없이 넓혀지고
    # 기존 행은 그대로 읽힌다 (사용자 원장 무손실).
    import sqlite3

    db = tmp_path / "swing-trader.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE paper_order_intent ("
            "trade_date TEXT NOT NULL, ticker TEXT NOT NULL, "
            "side TEXT NOT NULL, ordered_qty INTEGER NOT NULL, "
            "kis_order_no TEXT, submit_status TEXT NOT NULL, "
            "recorded_at TEXT NOT NULL, PRIMARY KEY (trade_date, ticker))"
        )
        conn.execute(
            "INSERT INTO paper_order_intent VALUES "
            "('2026-05-18', '005930', 'buy', 1, 'A', 'submitted', 'x')"
        )

    led = PaperLedger(db)  # 마이그레이션이 여기서 돈다
    assert led.was_ordered(date(2026, 5, 18), "005930") is True
    (row,) = led.orders_for_day(date(2026, 5, 18))
    assert row["ordered_qty"] == 1 and row["submit_status"] == "submitted"
    assert led.open_intents() == []
    # 넓어진 뒤에는 새 의도도 정상 적재된다
    led.record_pending_intent(date(2026, 5, 19), "000660", "buy", 2)
    assert led.has_open_intent("000660") is True
    # 두 번째 열기도 무해(멱등 마이그레이션)
    assert PaperLedger(db).has_open_intent("000660") is True
