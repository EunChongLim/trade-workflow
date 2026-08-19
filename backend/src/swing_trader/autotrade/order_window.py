"""장 운영시간 밖 발주 금지 가드 (감사 P0 #1 최소 방어).

왜 필요한가 — `scheduler.py`의 EOD 트리거는 KST 15:40이고
`KisTradeClient._order_cash`는 ``ORD_DVSN="01"``(시장가) 고정이다. KRX
정규장은 **15:30 마감**이라 15:40 시장가 주문은 거래소에 닿을 수 없다.
그런데 거부는 ``DataSourceError`` → ``status="rejected"`` 원장 기록으로
*정상 처리*되고 `run_eod`는 ``"ran"``을 반환하며 거래일을 처리됨으로
마킹한다 — **"가동 중"인데 한 주도 못 사는 상태가 조용히 무기한 지속**된다.

이 가드는 그 발주를 **KIS에 닿기 전에 로컬에서** 차단하고, 무엇이 왜
막혔는지를 호출자가 알림·로그로 표면화할 수 있게 목록으로 남긴다.
거부 자체를 없애지는 못한다(구조 분리 = 발굴 15:40 / 발주 익일 개장이
근본 해결이고 별도 작업이다). 여기서 보장하는 것은 **조용하지 않게 하는
것** 하나다.

적용 범위는 **무인 경로 한정**이다 — 발주 잡(`execute.run_execution`)이
실제 창을 여닫고, 발굴 잡(`scheduler.eod_tick`)은 "발굴이 계좌에 손대지
않았다"는 *단언*으로 감싼다. 캔버스 수동 실행(`api/pipeline.py`)은 감싸지
않으므로, "KIS가 15:40 시장가를 실제로 어떻게 처리하는가"의 HITL 1회 확인은
그대로 가능하다.

두 호출부 모두 **자기가 계산한 시각을 ``now_fn``으로 주입**한다. 이 모듈은
스스로 시계를 읽지 않는다 (아래 ``OrderWindowGuard`` 참조).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..data_sources.errors import DataSourceError

_logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")

# KRX 정규장 (09:00~15:30 KST). 시간외 종가·단일가는 ORD_DVSN이 달라
# (현재 클라이언트는 "01"=시장가 고정) 이 창에 포함하지 않는다.
SESSION_OPEN = (9, 0)
SESSION_CLOSE = (15, 30)

_GUARD_SOURCE = "autotrade-order-window"


def to_kst(now: datetime) -> datetime:
    """tz-aware면 KST로 환산, naive면 이미 KST 벽시계로 간주(테스트·cron 공용)."""
    return now.astimezone(KST) if now.tzinfo is not None else now


def in_session(now: datetime) -> bool:
    """지금이 시장가 주문을 낼 수 있는 정규장 시간인가."""
    n = to_kst(now)
    return SESSION_OPEN <= (n.hour, n.minute) < SESSION_CLOSE


class OrderWindowGuard:
    """TradeClient 프록시 — 정규장 밖 매수·매도 발주를 로컬에서 차단.

    주문 두 표면(``order_cash_buy``/``order_cash_sell``)만 가로채고 나머지
    (잔고·체결·당일 주문 조회)는 그대로 위임한다. 차단은 ``DataSourceError``
    로 알려 기존 거부 경로를 그대로 탄다 — 가정 체결 없이 원장에
    ``rejected``로 남고 재시도하지 않는다.

    ``now_fn``은 **필수**다. 예전에는 벽시계(``datetime.now(KST)``)로 기본값을
    뒀는데, 그 기본값이 **조용한 어긋남의 발생원**이었다: 틱은 주입된 ``now``로
    판정하고 가드는 벽시계를 보므로 둘이 갈리면 "장중이라 판정 → 가드가
    소각"(또는 그 반대)이 난다. 두 호출부(발굴 `eod_tick`·발주
    `run_execution`)가 모두 이미 자기 ``moment``를 들고 있으므로, 기본값을
    없애 **주입을 빠뜨리면 즉시 TypeError**가 나게 한다 — 어긋남을 런타임
    미스터리가 아니라 조립 시점 오류로 옮긴다.
    """

    def __init__(self, inner: Any, *, now_fn: Any) -> None:
        self._inner = inner
        self._now_fn = now_fn
        # 이번 실행에서 막힌 발주 설명 목록 — 호출자가 알림·로그로 쓴다.
        self.blocked: list[str] = []

    def order_cash_buy(self, ticker: str, qty: int) -> Any:
        return self._guarded("매수", "order_cash_buy", ticker, qty)

    def order_cash_sell(self, ticker: str, qty: int) -> Any:
        return self._guarded("매도", "order_cash_sell", ticker, qty)

    def _guarded(
        self, label: str, attr: str, ticker: str, qty: int
    ) -> Any:
        now = self._now_fn()
        if in_session(now):
            return getattr(self._inner, attr)(ticker, qty)
        desc = f"{label} {ticker} {qty}주"
        self.blocked.append(desc)
        clock = to_kst(now).strftime("%H:%M")
        _logger.warning(
            "장 시간 밖 발주 차단 — %s (now=%s KST, 허용 %02d:%02d~%02d:%02d)",
            desc,
            clock,
            *SESSION_OPEN,
            *SESSION_CLOSE,
        )
        raise DataSourceError(
            source=_GUARD_SOURCE,
            query=f"{attr} {ticker} x{qty}",
            cause=RuntimeError(
                f"정규장 밖({clock} KST)이라 시장가 주문을 내지 않았습니다 "
                f"— 발주 허용 {SESSION_OPEN[0]:02d}:{SESSION_OPEN[1]:02d}"
                f"~{SESSION_CLOSE[0]:02d}:{SESSION_CLOSE[1]:02d} KST"
            ),
        )

    def __getattr__(self, name: str) -> Any:
        # 비공개 속성은 위임하지 않는다 — __init__ 이전 접근이 무한 재귀로
        # 번지는 것을 막는다.
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._inner, name)
