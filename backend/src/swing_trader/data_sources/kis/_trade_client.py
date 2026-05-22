"""KisTradeClient — Phase 2 모의 전용 주문 클라이언트 (ADR 0005/0006).

데이터(KisClient, GET)와 **분리된 별도 주문 클라이언트**. 모의 도메인
(`openapivts...:29443`)을 코드에 고정하고 생성 시 assert — 환경변수만으로
실계좌를 가리킬 수 없다(ADR 0006 모의 전용 하드가드). 자격증명은 데이터와
분리된 `KIS_TRADE_*`. 실 모의주문 검증은 HITL(사용자 본인 모의계좌).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from .._http import install_default_timeout
from ..errors import DataSourceError
from ._token import KisTokenManager

# 모의 도메인 — 코드 고정. 실전(:9443)은 본 클라이언트에 존재하지 않는다.
_MOCK_BASE = "https://openapivts.koreainvestment.com:29443"
_ORDER_CASH_PATH = "/uapi/domestic-stock/v1/trading/order-cash"
_CCLD_PATH = "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
_BALANCE_PATH = "/uapi/domestic-stock/v1/trading/inquire-balance"
_TR_BUY = "VTTC0012U"  # 모의 현금 매수 (실전 TTTC0012U는 본 클라 미보유)
_TR_SELL = "VTTC0011U"  # 모의 현금 매도 (실전 TTTC0011U는 본 클라 미보유)
_TR_CCLD = "VTTC0081R"  # 모의 일별주문체결조회 (3개월이내)
_TR_BALANCE = "VTTC8434R"  # 모의 주식잔고조회 (실전 TTTC8434R)


def _split_account(account: str) -> tuple[str, str]:
    """`"CANO-PRDT"` → (CANO 8, ACNT_PRDT_CD 2). KIS 포탈 표기 형식."""
    parts = account.split("-")
    if len(parts) != 2 or len(parts[0]) != 8 or len(parts[1]) != 2:
        raise DataSourceError(
            source="kis-trade",
            query="account",
            cause=ValueError(
                f"KIS_TRADE_ACCOUNT must be 'CANO(8)-PRDT(2)', got {account!r}"
            ),
        )
    return parts[0], parts[1]


class KisTradeClient:
    def __init__(
        self,
        token_manager: KisTokenManager,
        *,
        app_key: str,
        app_secret: str,
        account: str,
        base_url: str = _MOCK_BASE,
        http_post: Callable[..., Any] | None = None,
        http_get: Callable[..., Any] | None = None,
    ) -> None:
        # 하드가드 (ADR 0006): 모의 도메인만 허용 — 실전 주입 즉시 거부.
        if base_url != _MOCK_BASE:
            raise DataSourceError(
                source="kis-trade",
                query="base_url",
                cause=RuntimeError(
                    f"trade client는 모의 도메인 전용 — live 차단 "
                    f"(ADR 0006). got {base_url!r}"
                ),
            )
        install_default_timeout()
        self._tm = token_manager
        self._app_key = app_key
        self._app_secret = app_secret
        self._cano, self._prdt = _split_account(account)
        self._base_url = _MOCK_BASE
        self._post = http_post if http_post is not None else requests.post
        self._get = http_get if http_get is not None else requests.get

    @classmethod
    def from_env(cls, cache_dir: Path) -> "KisTradeClient":
        """`KIS_TRADE_*` 자격증명으로 조립. 모의 도메인 고정(ADR 0006)."""
        import os

        key = os.environ.get("KIS_TRADE_APP_KEY", "")
        secret = os.environ.get("KIS_TRADE_APP_SECRET", "")
        account = os.environ.get("KIS_TRADE_ACCOUNT", "")
        if not key or not secret or not account:
            raise DataSourceError(
                source="kis-trade",
                query="from_env",
                cause=RuntimeError(
                    "KIS_TRADE_APP_KEY / KIS_TRADE_APP_SECRET / "
                    "KIS_TRADE_ACCOUNT 미설정 — backend/.env에 모의 키·계좌 "
                    "(.env.example 참고). 데이터 키(KIS_DATA_*)와 별개."
                ),
            )
        cache_dir = Path(cache_dir)
        tm = KisTokenManager(
            key,
            secret,
            base_url=_MOCK_BASE,
            cache_path=cache_dir / "kis_trade_token.json",
        )
        return cls(
            tm, app_key=key, app_secret=secret, account=account,
            base_url=_MOCK_BASE,
        )

    def _headers(self, tr_id: str) -> dict[str, str]:
        return {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self._tm.token()}",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }

    def _order_cash(
        self, ticker: str, qty: int, tr_id: str
    ) -> dict[str, Any]:
        """모의계좌 현금 시장가 주문 (매수=VTTC0012U / 매도=VTTC0011U).

        경로·바디 동일, tr_id만 다르다(KIS 규약). 시장가(ORD_DVSN=01,
        ORD_UNPR=0). SLL_TYPE 미입력 → 모의 매도 시 일반매도 기본.
        """
        query = f"{_ORDER_CASH_PATH} {tr_id}"
        body = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._prdt,
            "PDNO": ticker,
            "ORD_DVSN": "01",  # 시장가
            "ORD_QTY": str(qty),
            "ORD_UNPR": "0",   # 시장가 → 단가 0
        }
        try:
            resp = self._post(
                f"{self._base_url}{_ORDER_CASH_PATH}",
                headers=self._headers(tr_id),
                json=body,
            )
            status = resp.status_code
            data = resp.json()
        except Exception as e:
            raise DataSourceError(
                source="kis-trade", query=query, cause=e
            ) from e
        if status != 200 or str(data.get("rt_cd", "")) != "0":
            raise DataSourceError(
                source="kis-trade",
                query=query,
                cause=RuntimeError(
                    f"{data.get('msg_cd', '')} {data.get('msg1', '')}".strip()
                    or f"HTTP {status}"
                ),
            )
        return data

    def order_cash_buy(self, ticker: str, qty: int) -> dict[str, Any]:
        """모의계좌 현금 시장가 매수 주문."""
        return self._order_cash(ticker, qty, _TR_BUY)

    def order_cash_sell(self, ticker: str, qty: int) -> dict[str, Any]:
        """모의계좌 현금 시장가 매도 주문 (S2 청산)."""
        return self._order_cash(ticker, qty, _TR_SELL)

    def _daily_ccld_rows(self) -> list[dict[str, Any]]:
        """당일 주문·체결 내역 행(VTTC0081R, 모의) — output1 리스트.

        inquire_order_fill(odno 매칭)·has_order_today(pdno 매칭) 공용.
        """
        from datetime import date

        today = date.today().strftime("%Y%m%d")
        query = f"{_CCLD_PATH} {_TR_CCLD}"
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._prdt,
            "INQR_STRT_DT": today,
            "INQR_END_DT": today,
            "SLL_BUY_DVSN_CD": "00",
            "INQR_DVSN": "00",
            "PDNO": "",
            "CCLD_DVSN": "00",
            "ORD_GNO_BRNO": "",
            "ODNO": "",
            "INQR_DVSN_3": "00",
            "INQR_DVSN_1": "",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        try:
            resp = self._get(
                f"{self._base_url}{_CCLD_PATH}",
                headers=self._headers(_TR_CCLD),
                params=params,
            )
            status = resp.status_code
            data = resp.json()
        except Exception as e:
            raise DataSourceError(
                source="kis-trade", query=query, cause=e
            ) from e
        if status != 200 or str(data.get("rt_cd", "")) != "0":
            raise DataSourceError(
                source="kis-trade",
                query=query,
                cause=RuntimeError(
                    f"{data.get('msg_cd', '')} {data.get('msg1', '')}".strip()
                    or f"HTTP {status}"
                ),
            )
        return data.get("output1", []) or []

    def inquire_order_fill(self, order_no: str) -> dict[str, Any]:
        """주문번호의 체결 상태 — 일별주문체결조회(VTTC0081R, 모의).

        반환 {order_no, filled_qty:int, avg_price:float, status}. 매칭
        주문 없으면 filled_qty=0(미체결로 간주, 가정 체결 금지).
        """
        for row in self._daily_ccld_rows():
            if str(row.get("odno", "")) == str(order_no):
                qty = int(float(row.get("tot_ccld_qty", "0") or "0"))
                avg = float(row.get("avg_prvs", "0") or "0")
                return {
                    "order_no": order_no,
                    "filled_qty": qty,
                    "avg_price": avg,
                    "status": "filled" if qty > 0 else "unfilled",
                }
        return {
            "order_no": order_no,
            "filled_qty": 0,
            "avg_price": 0.0,
            "status": "unfilled",
        }

    def has_order_today(self, ticker: str) -> bool:
        """당일 그 종목 주문이 KIS에 1개라도 있나 — 일별주문체결조회
        (VTTC0081R, 모의). S3 dedup의 KIS 안전망: crash로 로컬 기록 못 한
        제출도 KIS가 안다(거부로 ccld에 안 뜨면 False — 로컬 의도가 보완).
        """
        return any(
            str(row.get("pdno", "")) == str(ticker)
            for row in self._daily_ccld_rows()
        )

    def recent_fills(self, limit: int = 20) -> list[dict[str, Any]]:
        """당일 실제 체결 N건 — 일별주문체결조회(VTTC0081R) output1에서
        tot_ccld_qty>0만(거부·미체결 제외 — S5 "최근 체결"은 실행 진실).
        side 권위 매핑: KIS 스펙 sll_buy_dvsn_cd 01=매도/02=매수.
        """
        fills: list[dict[str, Any]] = []
        for row in self._daily_ccld_rows():
            qty = int(float(row.get("tot_ccld_qty", "0") or "0"))
            if qty <= 0:
                continue  # 미체결·거부 제외 (의도≠체결)
            fills.append(
                {
                    "order_no": str(row.get("odno", "")),
                    "ticker": str(row.get("pdno", "")),
                    "side": (
                        "buy"
                        if str(row.get("sll_buy_dvsn_cd", "")) == "02"
                        else "sell"
                    ),
                    "filled_qty": qty,
                    "avg_price": float(row.get("avg_prvs", "0") or "0"),
                    "time": str(row.get("ord_tmd", "")),
                }
            )
            if len(fills) >= limit:
                break
        return fills

    def inquire_balance(self) -> list[dict[str, Any]]:
        """모의계좌 보유 포지션 — 주식잔고조회(VTTC8434R, 모의).

        반환 [{ticker, qty:int, avg_price:float}, ...]. 보유수량 0 행은
        제외. 진입일(entry_date)은 KIS 잔고에 없다 — time 청산은 S3
        원장 범위(ADR 0005 개정 2026-05-19). 읽기 전용.
        """
        query = f"{_BALANCE_PATH} {_TR_BALANCE}"
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._prdt,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "01",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "00",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        try:
            resp = self._get(
                f"{self._base_url}{_BALANCE_PATH}",
                headers=self._headers(_TR_BALANCE),
                params=params,
            )
            status = resp.status_code
            data = resp.json()
        except Exception as e:
            raise DataSourceError(
                source="kis-trade", query=query, cause=e
            ) from e
        if status != 200 or str(data.get("rt_cd", "")) != "0":
            raise DataSourceError(
                source="kis-trade",
                query=query,
                cause=RuntimeError(
                    f"{data.get('msg_cd', '')} {data.get('msg1', '')}".strip()
                    or f"HTTP {status}"
                ),
            )
        held: list[dict[str, Any]] = []
        for row in data.get("output1", []) or []:
            qty = int(float(row.get("hldg_qty", "0") or "0"))
            if qty <= 0:
                continue
            held.append(
                {
                    "ticker": str(row.get("pdno", "")),
                    "qty": qty,
                    "avg_price": float(row.get("pchs_avg_pric", "0") or "0"),
                }
            )
        return held

    def inquire_cash_balance(self) -> dict[str, float]:
        """모의계좌 자본 요약(VTTC8434R output2). 반환 {cash, equity}.

        cash=dnca_tot_amt(예수금총금액, D+0 가용), equity=tot_evlu_amt
        (총평가금액=현금+보유종목 평가). 실테스트 sizing(decide_qty)의
        자본 입력 출처. ADR 0005(개정 2026-05-20) §sizing.
        """
        query = f"{_BALANCE_PATH} {_TR_BALANCE} cash-summary"
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._prdt,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "01",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "00",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        try:
            resp = self._get(
                f"{self._base_url}{_BALANCE_PATH}",
                headers=self._headers(_TR_BALANCE),
                params=params,
            )
            status = resp.status_code
            data = resp.json()
        except Exception as e:
            raise DataSourceError(
                source="kis-trade", query=query, cause=e
            ) from e
        if status != 200 or str(data.get("rt_cd", "")) != "0":
            raise DataSourceError(
                source="kis-trade",
                query=query,
                cause=RuntimeError(
                    f"{data.get('msg_cd', '')} {data.get('msg1', '')}".strip()
                    or f"HTTP {status}"
                ),
            )
        out2 = data.get("output2") or []
        summary = out2[0] if out2 else {}
        return {
            "cash": float(summary.get("dnca_tot_amt", "0") or "0"),
            "equity": float(summary.get("tot_evlu_amt", "0") or "0"),
        }
