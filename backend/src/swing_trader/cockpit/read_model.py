"""조종석 읽기 모델 — PRD §6 계약을 조립하는 순수 함수들.

## 세 가지 상태를 뭉개지 않는다

| 뜻 | 표현 |
|---|---|
| 있다 / 없다 | ``status="ok"`` + ``items=[]`` (없음도 **아는 것**이다) |
| 모른다 — 조회했는데 실패 | ``status="error"`` + ``error`` 사유 |
| 모른다 — **아직 조회한 적 없음** | ``status="unknown"`` + ``message`` |

세 번째가 이 작업에서 새로 생긴 자리다. 상황판이 첫 화면이라 KIS를 자동으로
때릴 수 없고(무거운 작업의 자동 트리거 거부), 그래서 "앱을 방금 켰고 아직
계좌를 안 봤다"가 정상 상태로 존재한다. 그것을 ``ok`` + 0원으로 그리면
**빈 계좌처럼 보이고**, ``error``로 그리면 **고장난 것처럼 보인다** — 둘 다
거짓말이다.

## 어떤 섹션이 스냅샷이고 어떤 섹션이 지금 값인가

- **스냅샷**(KIS를 봐야 아는 것): ``account`` · ``positions`` · ``market_gate``
- **지금 값**(로컬 파일만 읽으면 아는 것): ``orders_today`` · ``autotrade`` · ``alerts``

섹션마다 ``as_of``를 실어 그 구분을 숨기지 않는다. 최상위 ``as_of``는
스냅샷(계좌) 기준 시각이다 — 화면이 "언제 값인지"를 항상 말할 수 있어야 한다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from ..autotrade.execute import OPEN_HOUR, OPEN_MINUTE
from ..autotrade.order_window import KST, to_kst
from ..autotrade.scheduler import EOD_HOUR, EOD_MINUTE

_logger = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_ERROR = "error"
# 계약 확장 (PRD §6 대비): "아직 조회한 적 없음". 위 모듈 docstring 참조.
STATUS_UNKNOWN = "unknown"

# 최상위 status — 스냅샷이 아예 없는 상태를 화면이 한 눈에 알 수 있게.
TOP_OK = "ok"
TOP_NEVER_REFRESHED = "never_refreshed"

NEVER_REFRESHED_MESSAGE = (
    "아직 계좌를 조회한 적이 없습니다 — [지금 조회]를 누르면 KIS 모의계좌를 "
    "한 번 읽어 옵니다. (없다는 뜻이 아닙니다.)"
)

NO_TRADE_CLIENT_MESSAGE = (
    "KIS 모의 주문 클라이언트가 설정되지 않았습니다(KIS_TRADE_*) — "
    "계좌를 조회할 수단이 없습니다."
)

# 무인 잡 두 개의 이름 — 알림·상황판이 같은 말을 쓰도록 한 벌만 둔다.
JOB_DISCOVERY = "발굴"
JOB_ORDER = "발주"

# 원장 상태 → 사람이 읽을 주문 상태. 계약 예시(접수·체결·미체결·실패)보다
# 넓다: 원장은 "계획만 해 둔 것"(pending)과 "집행하지 않기로 한 것"(skipped·
# expired)을 실제로 구분해 갖고 있고, 그것을 4칸에 우겨넣으면 정확히 이 작업이
# 없애려는 뭉개기가 된다. 체결 여부는 **로컬 원장이 모른다**(KIS 당일 체결
# 조회가 필요) — 그래서 ``submitted``는 "체결"이 아니라 "접수"다.
ORDER_STATE_LABEL = {
    "pending": "계획",
    "sending": "전송 중",
    "submitted": "접수",
    "rejected": "실패",
    "skipped": "건너뜀",
    "expired": "만료",
}

# 체결 확인(S1 #2)이 붙은 뒤의 상태. ``submitted``는 이제 종착이 아니라
# **중간역**이다 — 접수(아직 안 물어봤다) / 접수·미체결(물어봤는데 안 붙었다) /
# 일부 체결 / 체결. 이 넷을 한 칸에 뭉개면 "냈다"와 "붙었다"가 다시 같은 말이
# 되고, 그것이 이 작업이 없애려던 거짓말이다.
FILL_STATE_LABEL = {
    "filled": "체결",
    "partial": "일부 체결",
    "unfilled": "접수(미체결)",
}

SIDE_LABEL = {"buy": "매수", "sell": "매도"}


# ── 섹션 조립 헬퍼 ──────────────────────────────────────────────────────────


def _ok(as_of: str | None, **fields: Any) -> dict[str, Any]:
    return {"status": STATUS_OK, "as_of": as_of, "error": None, "message": None, **fields}


def _error(as_of: str | None, detail: str, **fields: Any) -> dict[str, Any]:
    # 인자 이름이 ``detail``인 이유: 섹션 필드에 ``reason``을 쓰는 곳(market_gate)이
    # 있어 ``reason=``이 겹치면 조용히 TypeError가 난다.
    return {
        "status": STATUS_ERROR,
        "as_of": as_of,
        "error": detail,
        "message": None,
        **fields,
    }


def _unknown(message: str, **fields: Any) -> dict[str, Any]:
    return {
        "status": STATUS_UNKNOWN,
        "as_of": None,
        "error": None,
        "message": message,
        **fields,
    }


def _iso(moment: datetime) -> str:
    return to_kst(moment).isoformat()


def _reason(exc: BaseException) -> str:
    text = str(exc).strip()
    return text or type(exc).__name__


# ── 스냅샷 섹션 (KIS를 봐야 아는 것) ────────────────────────────────────────


def paper_exit_params(active_spec: dict[str, Any] | None) -> dict[str, Any]:
    """활성 스펙의 실테스트 Trade 파라미터 — 청산 임계값의 출처.

    **무인에서 청산은 노드가 아니라 이 파라미터가 한다**(PRD §2: 실테스트는
    발굴 역할만 실행하므로 청산 노드 배선은 실행되지 않는다). 그래서 보유
    종목의 손절·익절 선은 여기서 나온다 — 캔버스의 청산 노드에서 읽으면
    화면이 **계좌에서 돌지 않는 규칙**을 보여 주게 된다.
    """
    if not isinstance(active_spec, dict):
        return {}
    for node in active_spec.get("nodes", []) or []:
        if not isinstance(node, dict) or node.get("type") != "trade":
            continue
        if node.get("disabled"):
            continue
        params = node.get("params") or {}
        if str(params.get("mode", "백테스트")) != "실테스트":
            continue
        return params
    return {}


def exit_levels_for(avg_price: float | None, params: dict[str, Any]) -> dict[str, Any]:
    """진입가(평균단가) 기준 손절·익절 가격. **못 구하면 null이지 0이 아니다.**"""

    def _level(key: str, sign: int) -> float | None:
        pct = params.get(key)
        if avg_price is None or avg_price <= 0 or not isinstance(pct, (int, float)):
            return None
        if pct <= 0:
            return None
        return round(avg_price * (1 + sign * float(pct)), 2)

    return {
        "stop_loss": _level("stop_loss_pct", -1),
        "take_profit": _level("take_profit_pct", +1),
    }


def build_account_section(
    trade_client: Any,
    *,
    as_of: str,
    baseline: tuple[date, float] | None = None,
) -> dict[str, Any]:
    """예수금·평가금액·전일 대비. 조회 실패는 **숨기지 않고** error로 말한다.

    ``pnl_today``는 예전에 **항상 null**이었다 — 전일 기준 자산이 로컬에도
    KIS 응답에도 없었기 때문이다. 이제 조종석 저장소가 계좌를 볼 때마다 그날
    총평가금액을 한 줄 남기고(``CockpitStore.record_equity``), 그 직전 기록이
    ``baseline``으로 들어온다. 기준선이 아직 없으면 **여전히 null**이다: 0으로
    채우면 "오늘 변동 없음"이라는 거짓말이 된다.

    ``baseline_date``를 함께 싣는 이유 — 연휴 뒤엔 "전일"이 나흘 전일 수 있다.
    무엇과 비교한 숫자인지 말하지 않으면 그 손익은 읽을 수 없는 값이다.
    """
    empty = {
        "cash": None,
        "total_value": None,
        "pnl_today": None,
        "pnl_today_pct": None,
        "baseline_date": None,
        "baseline_value": None,
    }
    if trade_client is None:
        return _error(as_of, NO_TRADE_CLIENT_MESSAGE, **empty)
    try:
        summary = trade_client.inquire_cash_balance()
        cash = float(summary["cash"])
        equity = float(summary["equity"])
    except Exception as e:  # noqa: BLE001 — 한 섹션 실패가 다른 섹션을 막지 않는다
        _logger.exception("조종석 계좌 조회 실패")
        return _error(as_of, f"계좌 조회 실패 — {_reason(e)}", **empty)
    pnl = pnl_pct = base_day = base_value = None
    if baseline is not None and baseline[1] > 0:
        base_day, base_value = baseline[0].isoformat(), float(baseline[1])
        pnl = round(equity - base_value, 2)
        pnl_pct = round(equity / base_value - 1, 6)
    return _ok(
        as_of,
        cash=cash,
        total_value=equity,
        pnl_today=pnl,
        pnl_today_pct=pnl_pct,
        baseline_date=base_day,
        baseline_value=base_value,
    )


def _last_closes(data_source: Any, tickers: list[str], today: date) -> dict[str, float]:
    """보유 종목의 최근 종가 — 없으면 그 종목만 빠진다(부분 성공).

    휴장·신규상장 직후처럼 오늘 봉이 없을 수 있어 달력 10일을 뒤로 잡고
    **마지막 봉**을 쓴다. 한 번의 조회로 끝내 KIS 호출 수를 종목 수와 무관하게 둔다.
    """
    if data_source is None or not tickers:
        return {}
    try:
        df = data_source.get_ohlcv(tickers, today - timedelta(days=10), today)
    except Exception:  # noqa: BLE001 — 시세 실패가 보유 목록 자체를 없애선 안 된다
        _logger.exception("조종석 보유 종목 시세 조회 실패")
        return {}
    out: dict[str, float] = {}
    if len(df) == 0:
        return out
    for ticker, group in df.sort_values("date").groupby("ticker"):
        try:
            close = float(group.iloc[-1]["close"])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if close > 0:
            out[str(ticker)] = close
    return out


def _names(data_source: Any, tickers: list[str]) -> dict[str, str]:
    if data_source is None or not tickers:
        return {}
    try:
        df = data_source.get_ticker_names(tickers)
    except Exception:  # noqa: BLE001 — 이름 없음은 보유 목록을 막을 이유가 아니다
        _logger.exception("조종석 종목명 조회 실패")
        return {}
    try:
        return {str(r["ticker"]): str(r["name"]) for _, r in df.iterrows()}
    except (KeyError, TypeError):
        return {}


def build_positions_section(
    trade_client: Any,
    data_source: Any,
    *,
    as_of: str,
    today: date,
    active_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """보유 종목 — **빈 목록(보유 없음)과 조회 실패를 가른다.**

    잔고 조회가 실패하면 ``error``다(모른다). 잔고가 비어 있으면 ``ok`` +
    ``items=[]``다(안다 — 없다). 시세·종목명만 실패하면 섹션은 ``ok``로 두고
    그 필드만 null로 둔다: 무엇을 몇 주 갖고 있는지는 이미 아는 사실이라
    가격을 못 구했다고 통째로 감추면 더 많은 것을 숨기게 된다.
    """
    if trade_client is None:
        return _error(as_of, NO_TRADE_CLIENT_MESSAGE, items=[])
    try:
        held = trade_client.inquire_balance()
    except Exception as e:  # noqa: BLE001
        _logger.exception("조종석 보유 종목 조회 실패")
        return _error(as_of, f"보유 종목 조회 실패 — {_reason(e)}", items=[])

    tickers = [str(p["ticker"]) for p in held]
    closes = _last_closes(data_source, tickers, today)
    names = _names(data_source, tickers)
    params = paper_exit_params(active_spec)

    items: list[dict[str, Any]] = []
    for pos in held:
        ticker = str(pos["ticker"])
        qty = int(pos["qty"])
        avg = float(pos["avg_price"]) if pos.get("avg_price") is not None else None
        current = closes.get(ticker)
        pnl = (current - avg) * qty if (current is not None and avg) else None
        pnl_pct = (current / avg - 1) if (current is not None and avg) else None
        items.append(
            {
                "ticker": ticker,
                "name": names.get(ticker),
                "qty": qty,
                "avg_price": avg,
                "current_price": current,
                "pnl": round(pnl, 2) if pnl is not None else None,
                "pnl_pct": round(pnl_pct, 6) if pnl_pct is not None else None,
                "exit_levels": exit_levels_for(avg, params),
            }
        )
    return _ok(as_of, items=items)


def build_market_gate_section(
    data_source: Any,
    *,
    as_of: str,
    today: date,
    active_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """활성 스펙의 시황 게이트 판정 — 열렸는가 닫혔는가.

    판정 규칙은 노드와 **같은 함수**(`evaluate_market_trend`)를 쓴다. 화면이
    자기 식으로 다시 계산하면 계좌에서 도는 게이트와 화면의 게이트가 갈린다.

    게이트 노드가 없는 스펙도 정상이다 — 그때는 실패가 아니라 ``open=null``
    ("판정 불가")로 그 사실을 말한다.
    """
    from ..nodes.library.filters import evaluate_market_trend

    if not isinstance(active_spec, dict):
        return _ok(as_of, open=None, reason="활성 스펙이 없어 시황 게이트를 판정하지 않습니다.")
    gates = [
        n
        for n in (active_spec.get("nodes", []) or [])
        if isinstance(n, dict)
        and n.get("type") == "market_trend_filter"
        and not n.get("disabled")
    ]
    if not gates:
        return _ok(
            as_of,
            open=None,
            reason="활성 스펙에 시황 게이트(시장 추세) 노드가 없습니다 — 시장 조건 없이 진입합니다.",
        )
    params = gates[0].get("params") or {}
    try:
        verdict = evaluate_market_trend(
            index=str(params.get("index", "KOSPI")),
            ma_period=int(params.get("ma_period", 50)),
            direction=str(params.get("direction", "above")),
            data_source=data_source,
            today=today,
        )
    except Exception as e:  # noqa: BLE001
        _logger.exception("조종석 시황 게이트 판정 실패")
        return _error(as_of, f"시황 게이트 판정 실패 — {_reason(e)}", open=None, reason=None)
    return _ok(as_of, open=verdict.passes, reason=verdict.reason)


def build_snapshot(
    *,
    now: datetime,
    trade_client: Any,
    data_source: Any,
    active_spec: dict[str, Any] | None,
    equity_baseline: tuple[date, float] | None = None,
) -> dict[str, Any]:
    """KIS를 봐야 아는 세 섹션을 한 번에 찍는다 — **여기가 유일한 KIS 경로다.**

    섹션마다 자기 실패를 담으므로 하나가 터져도 나머지는 값이 남는다(부분 성공).
    """
    as_of = _iso(now)
    today = to_kst(now).date()
    return {
        "as_of": as_of,
        "account": build_account_section(
            trade_client, as_of=as_of, baseline=equity_baseline
        ),
        "positions": build_positions_section(
            trade_client, data_source, as_of=as_of, today=today, active_spec=active_spec
        ),
        "market_gate": build_market_gate_section(
            data_source, as_of=as_of, today=today, active_spec=active_spec
        ),
    }


# ── 지금 값 섹션 (로컬만 읽으면 아는 것) ────────────────────────────────────


def _hhmm(raw: Any) -> str | None:
    """UTC ISO 타임스탬프 → KST ``HH:MM``. 못 읽으면 None (지어내지 않는다)."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=KST)
    return moment.astimezone(KST).strftime("%H:%M")


def _price(row: dict[str, Any], key: str) -> float | None:
    """원장의 가격 한 칸 — **``NULL``(모른다)과 ``0``(값이다)을 가른다.**

    원장은 이 둘을 일부러 나눠 갖고 있다(``fill_price=NULL`` = "아직 체결을
    물어보지 않았다"). 여기서 ``if row.get(key)``로 읽으면 0이 다시 null로
    접혀, 읽기 층이 원장의 구분을 되돌린다. 0원 체결이 현실에 없다는 것은
    이 코드가 옳다는 근거가 아니라 **버그가 아직 안 보인다는 뜻**일 뿐이다.
    """
    value = row.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _order_item(row: dict[str, Any]) -> dict[str, Any]:
    status = str(row.get("submit_status", ""))
    reason = row.get("intent_reason")
    state = ORDER_STATE_LABEL.get(status, status)
    plan_price = _price(row, "plan_price")
    # 체결 확인이 붙은 행만 상태·가격을 갈아 끼운다. ``fill_status``가 없으면
    # 아직 물어보지 않은 것이라 종전대로 "접수" + 계획 기준가다.
    fill_status = row.get("fill_status")
    filled_qty = row.get("filled_qty")
    fill_price = _price(row, "fill_price")
    if status == "submitted" and isinstance(fill_status, str) and fill_status:
        state = FILL_STATE_LABEL.get(fill_status, state)
    return {
        # 집행 시각이 있으면 그것, 없으면 의도가 태어난 시각. 둘 다 못 읽으면
        # null — 원장이 모르는 시각을 화면이 지어내지 않는다.
        "at": _hhmm(row.get("executed_at")) or _hhmm(row.get("recorded_at")),
        "side": SIDE_LABEL.get(str(row.get("side", "")), str(row.get("side", ""))),
        "ticker": str(row.get("ticker", "")),
        "qty": int(row.get("ordered_qty") or 0),
        # **체결가가 있으면 체결가**, 없으면 계획 기준가다. 무엇을 보고 있는지
        # 화면이 말할 수 있도록 둘을 각각의 필드로도 싣는다 — ``price``만
        # 남기면 "이 숫자가 실제로 낸 값인가"에 다시 답할 수 없다.
        # ``is not None`` — 체결가를 **확인했다**는 사실이 기준이지 그 값이
        # 0이 아니라는 사실이 기준이 아니다.
        "price": fill_price if fill_price is not None else plan_price,
        "plan_price": plan_price,
        "fill_price": fill_price,
        "filled_qty": int(filled_qty) if filled_qty is not None else None,
        "state": state,
        # "왜 샀는지"는 원장에 없다 — 청산 의도만 사유(stop_loss/take_profit/
        # account_block)를 싣고 진입 의도는 빈 문자열로 적힌다. 없는 것을
        # 지어내지 않고 null로 둔다.
        "reason": reason if isinstance(reason, str) and reason else None,
        "intent_date": str(row.get("trade_date", "")) or None,
        "executed_date": str(row.get("executed_date")) if row.get("executed_date") else None,
    }


def build_orders_section(ledger: Any, *, now: datetime, as_of: str) -> dict[str, Any]:
    """오늘의 주문 — 오늘 태어난 의도 ∪ 오늘 집행된 의도.

    두 날짜를 다 보는 이유가 발굴/발주 분리다: 어제 15:40에 판정한 의도가
    오늘 09:05에 집행된다. 의도일만 보면 **오늘 계좌에 나간 주문이 목록에서
    사라진다**.
    """
    if ledger is None:
        return _error(as_of, "주문 원장이 배선되지 않았습니다.", items=[])
    today = to_kst(now).date().isoformat()
    try:
        rows = ledger.recent_orders(200)
    except Exception as e:  # noqa: BLE001
        _logger.exception("조종석 주문 원장 조회 실패")
        return _error(as_of, f"주문 원장 조회 실패 — {_reason(e)}", items=[])
    todays = [
        r
        for r in rows
        if str(r.get("trade_date", "")) == today or str(r.get("executed_date", "")) == today
    ]
    return _ok(as_of, items=[_order_item(r) for r in todays])


def next_job_after(now: datetime) -> dict[str, Any]:
    """다음에 돌 무인 잡 — 발굴 15:40 / 발주 09:05 중 먼저 오는 것.

    주말은 건너뛴다(두 잡 모두 주말엔 무동작으로 끝난다). 공휴일은 여기서
    알 수 없다 — KIS 달력을 물으면 그것이 곧 자동 조회라, 화면은 "다음 예정"
    까지만 말하고 실제 영업일 판정은 잡 자신이 한다.
    """
    moment = to_kst(now)
    for offset in range(0, 8):
        day = moment.date() + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        for name, hour, minute in (
            (JOB_ORDER, OPEN_HOUR, OPEN_MINUTE),
            (JOB_DISCOVERY, EOD_HOUR, EOD_MINUTE),
        ):
            at = datetime.combine(day, datetime.min.time(), tzinfo=KST).replace(
                hour=hour, minute=minute
            )
            if at > moment:
                return {"name": name, "at": at.isoformat()}
    return {"name": JOB_ORDER, "at": None}  # pragma: no cover - 8일 안에 반드시 잡힌다


def build_autotrade_section(
    autotrade_store: Any,
    ledger: Any,
    *,
    now: datetime,
    as_of: str,
    scheduler_running: bool,
) -> dict[str, Any]:
    """자동매매 상태 — ``running`` | ``stopped`` | ``waiting`` | ``disconnected``.

    **스케줄러 기동 여부를 먼저 본다.** 활성 스펙이 있어도 스케줄러가 안 떠
    있으면 15:40에 아무 일도 일어나지 않는다 — 그 상태를 "가동 중"이라고
    표시하는 것이 이 저장소가 반복해 걷어낸 조용한 실패의 원형이다.
    """
    try:
        spec = autotrade_store.get_active_spec()
        stopped = autotrade_store.get_stopped()
        label = autotrade_store.get_active_spec_label()
        last = ledger.last_processed_trade_day() if ledger is not None else None
    except Exception as e:  # noqa: BLE001
        _logger.exception("조종석 자동매매 상태 조회 실패")
        return _error(
            as_of,
            f"자동매매 상태 조회 실패 — {_reason(e)}",
            state=None,
            active_spec=None,
            active_spec_activated_at=None,
            active_spec_node_count=None,
            next_job=None,
            last_processed_trade_day=None,
            stopped_reason=None,
        )
    if not scheduler_running:
        state = "disconnected"
    elif stopped is not None:
        state = "stopped"
    elif spec is not None:
        state = "running"
    else:
        state = "waiting"
    nodes = spec.get("nodes", []) if isinstance(spec, dict) else None
    # 스펙이 없으면 라벨도 없다 — 없는 스펙의 이름이 남아 있으면(저장이 어긋난
    # 경우) 그것을 그리는 쪽이 더 큰 거짓말이다.
    label = label if isinstance(label, dict) and spec is not None else None
    return _ok(
        as_of,
        state=state,
        # 활성 스펙의 **이름** = 활성화 시점의 캔버스 키. 라벨일 뿐이며 무엇이
        # 도는지는 저장된 스펙 본문이 정한다. 키 없이 활성화된 스펙(이 필드가
        # 생기기 전에 활성화됐거나 이름 없는 초안)은 **null**이다 — 지어내지
        # 않는다. ``active_spec_activated_at``이 "이 이름의 캔버스를 언제 찍은
        # 사본인가"를 말한다: 활성화 뒤 캔버스를 고치면 이름은 같고 내용은
        # 다르므로, 시각 없이는 이름이 조용히 거짓말을 하게 된다.
        active_spec=label["key"] if label else None,
        active_spec_activated_at=label["activated_at"] if label else None,
        active_spec_node_count=len(nodes) if nodes is not None else None,
        next_job=next_job_after(now) if scheduler_running else None,
        last_processed_trade_day=last.isoformat() if last else None,
        stopped_reason=stopped.get("reason") if isinstance(stopped, dict) else None,
    )


def build_alerts_section(
    cockpit_store: Any, *, as_of: str, limit: int = 20
) -> dict[str, Any]:
    try:
        items = cockpit_store.alerts(limit)
    except Exception as e:  # noqa: BLE001
        _logger.exception("조종석 알림 조회 실패")
        return _error(as_of, f"알림 조회 실패 — {_reason(e)}", items=[])
    return _ok(as_of, items=items)


# ── 최상위 조립 ─────────────────────────────────────────────────────────────

_SNAPSHOT_SECTIONS = ("account", "positions", "market_gate")


def build_today(
    *,
    now: datetime,
    snapshot: dict[str, Any] | None,
    autotrade_store: Any,
    ledger: Any,
    cockpit_store: Any,
    scheduler_running: bool,
) -> dict[str, Any]:
    """``GET /cockpit/today``의 응답 — **KIS 호출 0**.

    스냅샷 세 섹션은 저장된 값을 그대로 싣고(없으면 ``unknown``), 나머지
    세 섹션은 로컬 파일에서 지금 값을 읽는다. 어느 쪽인지는 섹션의 ``as_of``가
    말한다.
    """
    live_as_of = _iso(now)
    payload: dict[str, Any] = {
        "as_of": snapshot.get("as_of") if snapshot else None,
        "status": TOP_OK if snapshot else TOP_NEVER_REFRESHED,
        "message": None if snapshot else NEVER_REFRESHED_MESSAGE,
    }
    for key in _SNAPSHOT_SECTIONS:
        section = (snapshot or {}).get(key)
        if isinstance(section, dict):
            payload[key] = section
        elif key == "positions":
            payload[key] = _unknown(NEVER_REFRESHED_MESSAGE, items=[])
        elif key == "market_gate":
            payload[key] = _unknown(NEVER_REFRESHED_MESSAGE, open=None, reason=None)
        else:
            payload[key] = _unknown(
                NEVER_REFRESHED_MESSAGE,
                cash=None,
                total_value=None,
                pnl_today=None,
                pnl_today_pct=None,
                baseline_date=None,
                baseline_value=None,
            )
    payload["orders_today"] = build_orders_section(ledger, now=now, as_of=live_as_of)
    payload["autotrade"] = build_autotrade_section(
        autotrade_store,
        ledger,
        now=now,
        as_of=live_as_of,
        scheduler_running=scheduler_running,
    )
    payload["alerts"] = build_alerts_section(cockpit_store, as_of=live_as_of)
    return payload
