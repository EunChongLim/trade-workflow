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


def test_order_cash_sell_posts_market_sell_with_mock_sell_tr_id():
    # S2: 청산 = 모의 현금 시장가 매도 (VTTC0011U). buy와 동일 경로/바디.
    fake = _FakePost()
    c = _client(fake)
    out = c.order_cash_sell("005930", 2)

    assert out["output"]["ODNO"] == "0001234567"
    call = fake.calls[0]
    assert call["url"] == (
        f"{_MOCK_BASE}/uapi/domestic-stock/v1/trading/order-cash"
    )
    assert call["headers"]["tr_id"] == "VTTC0011U"  # 모의 매도
    b = call["json"]
    assert b["CANO"] == "12345678" and b["ACNT_PRDT_CD"] == "01"
    assert b["PDNO"] == "005930"
    assert b["ORD_DVSN"] == "01"   # 시장가
    assert b["ORD_QTY"] == "2"
    assert b["ORD_UNPR"] == "0"


def test_order_cash_sell_rejected_raises_informative_error():
    bad = _FakePost(body={"rt_cd": "1", "msg_cd": "APBK0551", "msg1": "매도가능수량 부족"})
    c = _client(bad)
    with pytest.raises(DataSourceError) as e:
        c.order_cash_sell("005930", 99999)
    assert "APBK0551" in str(e.value.cause)


def test_inquire_balance_returns_held_positions_skipping_zero_qty():
    # S2: 청산 대상 보유 포지션 — pdno/hldg_qty/pchs_avg_pric (VTTC8434R).
    g = _FakeGet({
        "rt_cd": "0",
        "output1": [
            {"pdno": "005930", "hldg_qty": "5", "pchs_avg_pric": "70100.0"},
            {"pdno": "000660", "hldg_qty": "0", "pchs_avg_pric": "0"},
            {"pdno": "035720", "hldg_qty": "3", "pchs_avg_pric": "42000"},
        ],
        "output2": [],
    })
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    held = c.inquire_balance()

    assert held == [
        {"ticker": "005930", "qty": 5, "avg_price": 70100.0},
        {"ticker": "035720", "qty": 3, "avg_price": 42000.0},
    ]
    call = g.calls[0]
    assert call["url"].endswith(
        "/uapi/domestic-stock/v1/trading/inquire-balance"
    )
    assert call["headers"]["tr_id"] == "VTTC8434R"  # 모의 잔고조회
    assert call["params"]["CANO"] == "12345678"
    assert call["params"]["ACNT_PRDT_CD"] == "01"


def test_inquire_balance_rejected_raises_informative_error():
    g = _FakeGet({"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "조회 실패"})
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    with pytest.raises(DataSourceError) as e:
        c.inquire_balance()
    assert "EGW00123" in str(e.value.cause)


def test_has_order_today_true_when_ticker_in_daily_ccld():
    # S3 dedup의 KIS 측 — 당일 ccld(VTTC0081R)에 그 종목 주문이 1개라도
    # 있으면 True (crash로 로컬 기록 못 한 제출의 안전망, ADR 0005 S3).
    g = _FakeGet({
        "rt_cd": "0",
        "output1": [
            {"odno": "0001", "pdno": "005930", "ord_qty": "2"},
            {"odno": "0002", "pdno": "000660", "ord_qty": "1"},
        ],
    })
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    assert c.has_order_today("005930") is True
    assert c.has_order_today("000660") is True
    assert c.has_order_today("035420") is False  # 당일 주문 없음
    call = g.calls[0]
    assert call["url"].endswith(
        "/uapi/domestic-stock/v1/trading/inquire-daily-ccld"
    )
    assert call["headers"]["tr_id"] == "VTTC0081R"


def test_has_order_today_false_on_empty_ccld():
    g = _FakeGet({"rt_cd": "0", "output1": []})
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    assert c.has_order_today("005930") is False


def test_recent_fills_maps_filled_rows_excluding_unfilled():
    # S5 "최근 체결" — 당일 ccld output1에서 실제 체결만(tot_ccld_qty>0).
    # side 권위 매핑(KIS 스펙 sll_buy_dvsn_cd 01=매도/02=매수).
    g = _FakeGet({
        "rt_cd": "0",
        "output1": [
            {"odno": "0001", "pdno": "005930", "sll_buy_dvsn_cd": "02",
             "tot_ccld_qty": "3", "avg_prvs": "70100", "ord_tmd": "091230"},
            {"odno": "0002", "pdno": "000660", "sll_buy_dvsn_cd": "01",
             "tot_ccld_qty": "5", "avg_prvs": "42000", "ord_tmd": "093000"},
            {"odno": "0003", "pdno": "035420", "sll_buy_dvsn_cd": "02",
             "tot_ccld_qty": "0", "avg_prvs": "0", "ord_tmd": "094500"},
        ],
    })
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    fills = c.recent_fills(limit=10)
    assert fills == [
        {"order_no": "0001", "ticker": "005930", "side": "buy",
         "filled_qty": 3, "avg_price": 70100.0, "time": "091230"},
        {"order_no": "0002", "ticker": "000660", "side": "sell",
         "filled_qty": 5, "avg_price": 42000.0, "time": "093000"},
    ]  # 0003 미체결(tot_ccld_qty=0) 제외 · 02→buy/01→sell
    assert g.calls[0]["headers"]["tr_id"] == "VTTC0081R"


def test_recent_fills_limit_caps_results():
    rows = [
        {"odno": str(i), "pdno": "005930", "sll_buy_dvsn_cd": "02",
         "tot_ccld_qty": "1", "avg_prvs": "100", "ord_tmd": "090000"}
        for i in range(5)
    ]
    g = _FakeGet({"rt_cd": "0", "output1": rows})
    c = KisTradeClient(
        _Tok(), app_key="TK", app_secret="TS", account="12345678-01",
        http_post=_FakePost(), http_get=g,
    )
    assert len(c.recent_fills(limit=2)) == 2
