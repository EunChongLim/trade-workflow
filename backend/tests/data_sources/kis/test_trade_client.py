"""KisTradeClient — Phase 2 모의 전용 주문 클라이언트 (ADR 0005/0006).

데이터 클라이언트(KisClient, GET)와 분리된 별도 주문 클라이언트.
모의 도메인 고정·하드가드(실전 차단), KIS_TRADE_* 자격증명.
실 모의주문은 HITL(사용자) — 여기선 fake http로 메커니즘만 검증.
"""

from __future__ import annotations

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis._trade_client import (
    KisTradeClient,
    _MOCK_BASE,
)

_LIVE_BASE = "https://openapi.koreainvestment.com:9443"


class _Tok:
    def token(self) -> str:
        return "BEAR"


class _FakePost:
    def __init__(self, body=None, status=200):
        self.calls: list[dict] = []
        self.body = body if body is not None else {
            "rt_cd": "0",
            "msg1": "정상처리",
            "output": {"KRX_FWDG_ORD_ORGNO": "00950", "ODNO": "0001234567"},
        }
        self.status = status

    def __call__(self, url, headers=None, json=None, **kw):
        self.calls.append({"url": url, "headers": headers, "json": json})

        class _R:
            status_code = self.status

            def json(_s):
                return self.body

        return _R()


def _client(post, account="12345678-01", **kw):
    return KisTradeClient(
        _Tok(),
        app_key="TK",
        app_secret="TS",
        account=account,
        http_post=post,
        **kw,
    )


def test_order_cash_buy_posts_market_order_to_mock_domain():
    fake = _FakePost()
    c = _client(fake)
    out = c.order_cash_buy("005930", 3)

    assert out["output"]["ODNO"] == "0001234567"  # 주문번호 반환
    call = fake.calls[0]
    assert call["url"] == (
        f"{_MOCK_BASE}/uapi/domestic-stock/v1/trading/order-cash"
    )
    assert call["headers"]["tr_id"] == "VTTC0012U"  # 모의 매수
    assert call["headers"]["authorization"] == "Bearer BEAR"
    b = call["json"]
    assert b["CANO"] == "12345678" and b["ACNT_PRDT_CD"] == "01"
    assert b["PDNO"] == "005930"
    assert b["ORD_DVSN"] == "01"          # 시장가
    assert b["ORD_QTY"] == "3"
    assert b["ORD_UNPR"] == "0"           # 시장가 → 단가 0


def test_live_domain_is_hard_blocked():
    # ADR 0006: trade client는 모의 도메인 전용 — 실전 주입 즉시 거부.
    with pytest.raises(DataSourceError) as e:
        _client(_FakePost(), base_url=_LIVE_BASE)
    assert "live 차단" in str(e.value.cause)


@pytest.mark.parametrize("bad", ["1234567-01", "12345678-1", "12345678", "x"])
def test_malformed_account_rejected(bad):
    with pytest.raises(DataSourceError):
        _client(_FakePost(), account=bad)


class _FakeGet:
    def __init__(self, body):
        self.calls: list[dict] = []
        self.body = body

    def __call__(self, url, headers=None, params=None, **kw):
        self.calls.append({"url": url, "headers": headers, "params": params})

        class _R:
            status_code = 200

            def json(_s):
                return self.body

        return _R()


def test_inquire_order_fill_returns_filled_qty_and_avg_price():
    # 주문 후 일별주문체결조회(VTTC0081R)로 그 주문번호 체결 상태 확인.
    g = _FakeGet({
        "rt_cd": "0",
        "output1": [
            {"odno": "0001234567", "tot_ccld_qty": "3",
             "avg_prvs": "70100", "ord_qty": "3"},
        ],
    })
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    f = c.inquire_order_fill("0001234567")
    assert f["filled_qty"] == 3
    assert f["avg_price"] == 70100.0
    assert f["order_no"] == "0001234567"
    call = g.calls[0]
    assert call["url"].endswith(
        "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
    )
    assert call["headers"]["tr_id"] == "VTTC0081R"  # 모의 3개월이내


def test_order_rejected_raises_informative_error():
    # rt_cd != 0 (예: 잔고부족/장마감) → 가정 체결 없이 명확 에러.
    bad = _FakePost(body={"rt_cd": "1", "msg_cd": "APBK0013", "msg1": "주문가능금액 부족"})
    c = _client(bad)
    with pytest.raises(DataSourceError) as e:
        c.order_cash_buy("005930", 99999)
    assert "APBK0013" in str(e.value.cause)
