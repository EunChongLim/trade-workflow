"""PaperLedger — 로컬 원장 (Phase 2 S3, ADR 0005 개정 2026-05-19 S3).

진실이 아니다 — 주문 *의도*와 처리한 거래일만 담는 로컬 SQLite. 포지션·
현금·체결가는 담지 않는다(포지션 진실원본 = KIS ``inquire_balance`` 단독).
기존 persist.py와 동일한 ``.cache/swing-trader.db`` 파일을 쓰되 테이블만
분리한다(stdlib sqlite3, 동일 컨벤션).

**발굴/발주 분리 (ADR 0005 개정 2026-08-18)** — 의도는 D일 15:40에
``pending``으로 태어나 D+1 개장 직후 집행된다. 그래서 이 테이블의
``trade_date``는 *집행일*이 아니라 **의도가 태어난 거래일**이고, 한 행의
생애가 일 경계를 넘는다. 상태 기계가 그 생애를 담는다::

    pending ──claim──▶ sending ──▶ submitted | rejected | skipped
       └──────────────────┴──────▶ expired

- ``pending``  : 발굴 잡이 적재. 아직 KIS에 닿지 않았다.
- ``sending``  : 발주 잡이 **원자적으로 선점**(CAS)한 상태. 이 전이가 곧
  일 경계를 넘는 멱등 키다 — 두 번 집행하려면 ``pending`` 행을 두 번
  선점해야 하는데 UPDATE가 한 번만 성공한다. 선점 후 crash로 남은 행은
  다음 발굴 잡이 ``expired``로 청소한다(재발주 아님 — 안전 방향).
- 나머지는 종결 상태. 종결된 행은 다시 열리지 않는다.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

# 무인 실행이라 원장 쓰기가 사후 재구성의 1차 근거다 — 발주 시도·결과와
# 거래일 완주를 로그로도 남긴다(감사 P0 #7). **비밀은 남기지 않는다**:
# 토큰·계좌번호는 이 계층에 애초에 오지 않고, 주문번호는 비밀이 아니다.
_logger = logging.getLogger(__name__)

# 이 원장이 소유한 테이블 — **거래 평면**이라 전역 `.cache/swing-trader.db`
# 한 벌만이 진실이다 (이슈 15 D항). 같은 파일에 발굴 기록(persist.py)이
# 동거하는 탓에 이슈 14의 사용자별 이관이 파일을 통째로 복사했고, 그 사본에
# 이 테이블들이 딸려 갔다. `user_data.prune_ledger_tables`가 사본 쪽을 걷어내며
# 어느 테이블이 원장의 것인지 여기서 읽는다 — 이름을 두 곳에 적지 않는다.
LEDGER_TABLES: tuple[str, ...] = ("paper_order_intent", "processed_trade_day")

# 아직 집행되지 않은 = 발주 잡이 손댈 수 있는 상태. ``sending``이 여기 있는
# 이유는 "선점했으나 결과를 못 적은" 행을 만료 청소가 볼 수 있어야 하기
# 때문이다 — 다만 *선점*은 ``pending``만 대상으로 한다(재발주 금지).
OPEN_INTENT_STATUSES: tuple[str, ...] = ("pending", "sending")

# 체결 확인 결과 3종. ``unfilled``은 "확인했는데 한 주도 안 붙었다"이고,
# 열이 NULL인 것은 "아직 확인하지 않았다"다 — 다른 사실이라 값을 나눈다.
FILL_FILLED = "filled"
FILL_PARTIAL = "partial"
FILL_UNFILLED = "unfilled"

# 기존 원장(발굴/발주 융합 시절)에 없던 열. ``ALTER TABLE ADD COLUMN``은
# 기존 행에 NULL을 채우므로 하위호환이 성립한다 — 옛 행은 전부 종결 상태
# (submitted/rejected)라 발주 잡의 ``pending`` 질의에 잡히지 않고, 그대로
# 최근 주문 패널·멱등 판정에 쓰인다.
_ADDED_COLUMNS: tuple[tuple[str, str], ...] = (
    # 왜 이 주문인가 — 청산 사유(stop_loss/take_profit/account_block) 또는
    # 진입 빈 문자열. 무인 실행의 "왜 팔았나"에 답하는 유일한 로컬 기록.
    ("intent_reason", "TEXT"),
    # 발굴일(D) 종가 — 발주 시점 재사이징의 폴백 기준가이자 계획 대비 실제
    # 대조의 기준점.
    ("plan_price", "REAL"),
    # 사이징 입력 — 발주 잡이 D+1 시가로 재계산하려면 의도가 이 계약을 함께
    # 실어 날라야 한다(활성 스펙을 다시 읽으면 그 사이 바뀐 스펙이 적용돼
    # "내가 판단한 것과 다른 수량"이 나간다).
    ("size_multiplier", "REAL"),
    ("max_positions", "INTEGER"),
    ("commission_pct", "REAL"),
    # 실제로 집행된 거래일 — 의도일(trade_date)과 다르다(D vs D+1).
    ("executed_date", "TEXT"),
    # ── 체결 확인 (S1 알림 4종) ──────────────────────────────────────────
    # 원장은 여기까지 오기 전에는 "주문을 접수시켰다"까지만 알았다. 실제로
    # 몇 주가 얼마에 붙었는지는 KIS 당일 체결 조회(VTTC0081R)만이 안다.
    # ``NULL``은 **아직 확인하지 않았다**이고 ``0``은 **확인했는데 안 붙었다**
    # 이다 — 둘을 뭉개면 "미체결"과 "모름"이 같은 말이 된다.
    ("filled_qty", "INTEGER"),
    ("fill_price", "REAL"),
    ("fill_status", "TEXT"),
    ("fill_checked_at", "TEXT"),
    # 집행(종결) **시각** UTC ISO — 날짜만으로는 "오늘 몇 시에 나갔나"에 답할 수
    # 없다. ``recorded_at``은 의도가 태어난 시각(전날 15:40)이라 그것을 집행
    # 시각인 양 보여 주면 조종석의 "오늘 주문" 목록이 거짓말을 한다. 없는 값을
    # 지어내지 않으려면 기록해 두는 수밖에 없다(옛 행은 NULL — 모른다).
    ("executed_at", "TEXT"),
)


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
            self._migrate(conn)

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """열 추가 마이그레이션 — 기존 DB를 제자리에서 넓힌다.

        새 파일이든 몇 달 된 원장이든 같은 코드가 돈다. 되돌리는 마이그레이션은
        두지 않는다(추가된 열은 전부 nullable이라 옛 코드가 읽어도 무해).
        """
        have = {r[1] for r in conn.execute("PRAGMA table_info(paper_order_intent)")}
        for name, decl in _ADDED_COLUMNS:
            if name not in have:
                conn.execute(
                    f"ALTER TABLE paper_order_intent ADD COLUMN {name} {decl}"
                )
                _logger.info("원장 스키마 확장 — paper_order_intent.%s", name)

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
        log = _logger.warning if submit_status != "submitted" else _logger.info
        log(
            "주문 기록 — %s %s %s %d주 order_no=%s status=%s",
            trade_date.isoformat(),
            ticker,
            side,
            qty,
            kis_order_no or "-",
            submit_status,
        )

    # ── 발굴/발주 분리: 의도 생애주기 (ADR 0005 개정 2026-08-18) ──

    def record_pending_intent(
        self,
        trade_date: date,
        ticker: str,
        side: str,
        qty: int,
        *,
        reason: str = "",
        plan_price: float | None = None,
        size_multiplier: float | None = None,
        max_positions: int | None = None,
        commission_pct: float | None = None,
    ) -> None:
        """발굴 잡이 만든 주문 의도를 ``pending``으로 적재 — **발주 0건**.

        ``record_order``와 같은 테이블·같은 키를 쓰는 것이 핵심이다: 그날
        그 종목에 대해 이미 한 행이 있으면(의도든 집행 결과든) 새 의도가
        들어가지 않는다(``INSERT OR IGNORE``) — (거래일, 종목) 멱등이
        의도 단계로 그대로 옮겨온다.
        """
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO paper_order_intent "
                "(trade_date, ticker, side, ordered_qty, kis_order_no, "
                "submit_status, recorded_at, intent_reason, plan_price, "
                "size_multiplier, max_positions, commission_pct) "
                "VALUES (?, ?, ?, ?, '', 'pending', ?, ?, ?, ?, ?, ?)",
                (
                    trade_date.isoformat(),
                    ticker,
                    side,
                    qty,
                    datetime.now(timezone.utc).isoformat(),
                    reason,
                    plan_price,
                    size_multiplier,
                    max_positions,
                    commission_pct,
                ),
            )
        _logger.info(
            "주문 의도 적재 — %s %s %s %d주 (사유=%s, 기준가=%s) status=pending",
            trade_date.isoformat(),
            ticker,
            side,
            qty,
            reason or "-",
            f"{plan_price:.0f}" if plan_price else "-",
        )

    def open_intents(self) -> list[dict[str, Any]]:
        """아직 집행되지 않은 의도 전부 (오래된 것 포함, 의도일 오름차순).

        발주 잡의 입력이자 만료 청소의 대상. *오래된 것을 숨기지 않는다* —
        묵은 의도를 조용히 빼면 "왜 안 샀나"가 다시 답할 수 없는 질문이 된다.
        """
        return self._select_intents(
            "WHERE submit_status IN (?, ?) ORDER BY trade_date, rowid",
            OPEN_INTENT_STATUSES,
        )

    def has_open_intent(self, ticker: str) -> bool:
        """그 종목에 **아직 집행되지 않은 의도**가 있는가 (일 경계 무관).

        같은 종목을 두 번 사는 경로 하나를 닫는다: D 의도가 아직 집행되지
        않았는데 D+1 발굴이 같은 종목을 또 고르는 경우 — KIS 잔고에도
        당일 주문에도 안 잡히므로 기존 dedup 두 겹이 전부 통과한다.
        """
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                "SELECT 1 FROM paper_order_intent WHERE ticker = ? "
                "AND submit_status IN (?, ?) LIMIT 1",
                (ticker, *OPEN_INTENT_STATUSES),
            )
            return cur.fetchone() is not None

    def claim_intent(self, trade_date: date, ticker: str) -> bool:
        """``pending`` → ``sending`` 원자적 선점. 성공하면 True.

        **일 경계를 넘는 멱등성의 실체다.** 거래일 마커는 발굴 잡의 것이라
        D+1 집행을 막아 주지 못하고, KIS 당일 ccld는 제출 *후*에나 보인다.
        단일 UPDATE의 rowcount가 "이 의도를 집행할 권리는 하나뿐"을 DB
        수준에서 보장한다 — 발주 잡이 두 번 돌아도(cron+기동 catch-up)
        두 번째는 0행을 얻고 아무것도 하지 않는다.
        """
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                "UPDATE paper_order_intent SET submit_status = 'sending' "
                "WHERE trade_date = ? AND ticker = ? AND submit_status = 'pending'",
                (trade_date.isoformat(), ticker),
            )
            claimed = cur.rowcount == 1
        if claimed:
            _logger.info("의도 선점 — %s %s", trade_date.isoformat(), ticker)
        return claimed

    def finalize_intent(
        self,
        trade_date: date,
        ticker: str,
        *,
        status: str,
        kis_order_no: str = "",
        qty: int | None = None,
        executed_date: date | None = None,
        reason: str | None = None,
    ) -> None:
        """선점한 의도를 종결 상태로 닫는다 (집행 결과·건너뜀·만료)."""
        sets = [
            "submit_status = ?",
            "kis_order_no = ?",
            "executed_date = ?",
            "executed_at = ?",
        ]
        args: list[Any] = [
            status,
            kis_order_no,
            executed_date.isoformat() if executed_date else None,
            datetime.now(timezone.utc).isoformat(),
        ]
        if qty is not None:
            sets.append("ordered_qty = ?")
            args.append(qty)
        if reason is not None:
            sets.append("intent_reason = ?")
            args.append(reason)
        args += [trade_date.isoformat(), ticker]
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                f"UPDATE paper_order_intent SET {', '.join(sets)} "
                "WHERE trade_date = ? AND ticker = ?",
                args,
            )
        log = _logger.info if status == "submitted" else _logger.warning
        log(
            "의도 종결 — %s %s status=%s order_no=%s 집행일=%s",
            trade_date.isoformat(),
            ticker,
            status,
            kis_order_no or "-",
            executed_date.isoformat() if executed_date else "-",
        )

    def expire_open_intents(self, before: date) -> int:
        """``before`` **이전** 의도일의 미집행 의도를 ``expired``로 닫는다.

        발굴 잡이 자기 판정 전에 부르는 청소다. 새 EOD 판정이 나왔다는 것은
        옛 판정이 쓰였어야 할 세션이 이미 지났다는 뜻이고, 전황식은 평균
        보유가 이틀도 안 되는 짧은 익절 누적 전략이라 하루 묵은 신호는
        *미뤄진* 게 아니라 *없어진* 것이다 (ADR 0005 개정 S4의
        "빠뜨린 날의 진입 기회" 판단을 의도 단계에 그대로 적용).

        선점 후 crash로 ``sending``에 멈춘 행도 여기서 닫힌다 — 재발주가
        아니라 만료다(중복 발주보다 미발주가 안전 방향).
        """
        with sqlite3.connect(self._db_path) as conn:
            cur = conn.execute(
                "UPDATE paper_order_intent SET submit_status = 'expired' "
                "WHERE trade_date < ? AND submit_status IN (?, ?)",
                (before.isoformat(), *OPEN_INTENT_STATUSES),
            )
            n = cur.rowcount or 0
        if n:
            _logger.warning(
                "묵은 주문 의도 %d건 만료 — 의도일 < %s (집행되지 않은 채 "
                "다음 판정이 나왔다)",
                n,
                before.isoformat(),
            )
        return n

    # ── 체결 확인 (S1) ──────────────────────────────────────────────────

    def unconfirmed_fills(self, executed_date: date) -> list[dict[str, Any]]:
        """그날 **접수한** 주문 중 아직 전량 체결을 확인하지 못한 것.

        체결 확인의 작업 목록이자, 이 목록이 비어 있으면 **KIS를 아예 부르지
        않는다**는 판정자다(호출 예산의 실체 — 주문이 없던 날은 0건).
        ``fill_status``가 ``filled``인 행은 다시 묻지 않는다: 체결은 되돌아가지
        않는 사실이라 한 번 확인하면 끝이다.
        """
        return self._select_intents(
            "WHERE submit_status = 'submitted' AND executed_date = ? "
            "AND (fill_status IS NULL OR fill_status != ?) ORDER BY rowid",
            (executed_date.isoformat(), FILL_FILLED),
        )

    def executed_on(self, executed_date: date) -> list[dict[str, Any]]:
        """그날 **집행된** 의도 전부(제출·거부·건너뜀·만료 포함).

        마감 보고가 "오늘 무엇을 했나"에 답하는 출처다. ``orders_for_day``는
        *의도일*로 뽑으므로 어제 판정→오늘 집행분이 빠진다.
        """
        return self._select_intents(
            "WHERE executed_date = ? ORDER BY rowid", (executed_date.isoformat(),)
        )

    def record_fill(
        self,
        trade_date: date,
        ticker: str,
        *,
        filled_qty: int,
        fill_price: float,
        fill_status: str,
        checked_at: datetime | None = None,
    ) -> None:
        """확인한 체결을 원장에 적는다 — **접수와 체결을 다른 열에 둔다.**

        ``ordered_qty``를 덮어쓰지 않는 것이 요점이다: "몇 주 주문했나"와
        "몇 주 붙었나"가 한 칸에 뭉개지면 부분체결이 사라진다.
        """
        moment = (checked_at or datetime.now(timezone.utc)).isoformat()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE paper_order_intent SET filled_qty = ?, fill_price = ?, "
                "fill_status = ?, fill_checked_at = ? "
                "WHERE trade_date = ? AND ticker = ?",
                (
                    int(filled_qty),
                    float(fill_price),
                    fill_status,
                    moment,
                    trade_date.isoformat(),
                    ticker,
                ),
            )
        log = _logger.info if fill_status == FILL_FILLED else _logger.warning
        log(
            "체결 확인 - %s %s %s %d주 @ %s",
            trade_date.isoformat(),
            ticker,
            fill_status,
            int(filled_qty),
            f"{fill_price:.0f}" if fill_price else "-",
        )

    def _select_intents(self, where: str, args: tuple) -> list[dict[str, Any]]:
        cols = (
            "trade_date, ticker, side, ordered_qty, kis_order_no, "
            "submit_status, recorded_at, intent_reason, plan_price, "
            "size_multiplier, max_positions, commission_pct, executed_date, "
            "executed_at, filled_qty, fill_price, fill_status, fill_checked_at"
        )
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                f"SELECT {cols} FROM paper_order_intent {where}", args
            ).fetchall()
        keys = cols.replace(" ", "").split(",")
        return [dict(zip(keys, r)) for r in rows]

    def orders_for_day(self, trade_date: date) -> list[dict[str, Any]]:
        """그날의 주문 의도 전부 — 무인 EOD 실행 결과 요약(제출/거부 건수)의
        출처. 원장이 이미 진실을 갖고 있어 별도 카운터를 만들지 않는다.

        ``trade_date``는 **의도가 태어난 거래일**이다(집행일이 아니다) —
        집행일은 ``executed_date`` 열이 따로 들고 있다.
        """
        return self._select_intents(
            "WHERE trade_date = ? ORDER BY rowid", (trade_date.isoformat(),)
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
        return self._select_intents("ORDER BY rowid DESC LIMIT ?", (limit,))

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
        _logger.info("거래일 처리 완료 마킹 — %s", trade_date.isoformat())
