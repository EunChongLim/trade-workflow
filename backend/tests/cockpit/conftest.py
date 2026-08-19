"""조종석 테스트 공용 fake — **KIS 실호출 0**을 구조적으로 보장한다.

여기 있는 어떤 객체도 네트워크에 닿지 않는다. 그리고 ``ExplodingTradeClient``는
"조회하지 않았다"를 *증명*하는 장치다 — 읽기 경로(``GET /cockpit/today``)가
실수로 계좌를 만지면 테스트가 실패한다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from swing_trader.autotrade.order_window import KST
from swing_trader.settings import SettingsStore

NOW = datetime(2026, 8, 19, 16, 5, tzinfo=KST)  # 수요일 장 마감 후


class FakeTradeClient:
    """KIS 모의계좌 대역 — 보유·예수금만 돌려준다(주문 메서드 없음)."""

    def __init__(
        self,
        held: list[dict[str, Any]] | None = None,
        cash: float = 9_500_000.0,
        equity: float = 10_120_000.0,
    ) -> None:
        self._held = held if held is not None else []
        self._cash = cash
        self._equity = equity
        self.balance_calls = 0

    def inquire_balance(self) -> list[dict[str, Any]]:
        self.balance_calls += 1
        return list(self._held)

    def inquire_cash_balance(self) -> dict[str, float]:
        self.balance_calls += 1
        return {"cash": self._cash, "equity": self._equity}


class BrokenTradeClient:
    """조회가 **실패**하는 계좌 — "없음"이 아니라 "모름"을 만드는 대역."""

    def inquire_balance(self):
        raise RuntimeError("KIS 잔고 조회 타임아웃")

    def inquire_cash_balance(self):
        raise RuntimeError("KIS 잔고 조회 타임아웃")


class ExplodingTradeClient:
    """만지는 순간 터진다 — 읽기 경로가 계좌를 보지 않았음을 증명한다."""

    def inquire_balance(self):
        raise AssertionError("읽기 경로가 KIS 잔고 조회까지 도달했다")

    def inquire_cash_balance(self):
        raise AssertionError("읽기 경로가 KIS 예수금 조회까지 도달했다")


class FakeDataSource:
    """시세·종목명·지수 대역. ``index_closes``로 시황 게이트 판정을 조종한다."""

    def __init__(
        self,
        closes: dict[str, float] | None = None,
        names: dict[str, str] | None = None,
        index_closes: list[float] | None = None,
    ) -> None:
        self._closes = closes or {}
        self._names = names or {}
        self._index_closes = index_closes

    def get_ohlcv(self, tickers, start, end) -> pd.DataFrame:
        rows = [
            {
                "ticker": t,
                "date": pd.Timestamp(end),
                "open": self._closes[t],
                "high": self._closes[t],
                "low": self._closes[t],
                "close": self._closes[t],
                "volume": 1000,
            }
            for t in tickers
            if t in self._closes
        ]
        return pd.DataFrame(rows)

    def get_ticker_names(self, tickers) -> pd.DataFrame:
        return pd.DataFrame(
            [{"ticker": t, "name": self._names[t]} for t in tickers if t in self._names]
        )

    def get_index_ohlcv(self, code, start, end) -> pd.DataFrame:
        if self._index_closes is None:
            raise RuntimeError("지수 조회 실패")
        n = len(self._index_closes)
        return pd.DataFrame(
            [
                {"date": pd.Timestamp(date(2026, 8, 19) - timedelta(days=n - i)), "close": c}
                for i, c in enumerate(self._index_closes)
            ]
        )


class FakeAutotradeStore:
    def __init__(self, spec=None, stopped=None, label=None) -> None:
        self._spec = spec
        self._stopped = stopped
        # None = **이름을 모른다**(이 필드가 생기기 전에 활성화됐거나 이름 없는
        # 초안). "스펙이 없다"와 다른 값이다.
        self._label = label

    def get_active_spec(self):
        return self._spec

    def get_stopped(self):
        return self._stopped

    def get_active_spec_label(self):
        return self._label


class BrokenAutotradeStore:
    def get_active_spec(self):
        raise RuntimeError("설정 파일 손상")

    def get_stopped(self):  # pragma: no cover - 위에서 이미 터진다
        raise RuntimeError("설정 파일 손상")

    def get_active_spec_label(self):  # pragma: no cover - 위에서 이미 터진다
        raise RuntimeError("설정 파일 손상")


class BrokenLedger:
    def recent_orders(self, limit=20):
        raise RuntimeError("원장 파일 잠김")

    def last_processed_trade_day(self):
        return None


def paper_spec(**trade_params: Any) -> dict[str, Any]:
    """실테스트 Trade 노드 1개짜리 최소 활성 스펙."""
    params = {"mode": "실테스트", "max_positions": 5}
    params.update(trade_params)
    return {
        "nodes": [
            {"id": "src", "type": "custom_tickers_source", "params": {"tickers": ["005930"]}},
            {"id": "tr", "type": "trade", "params": params},
        ],
        "edges": [{"source": "src", "target": "tr"}],
    }


def with_market_gate(spec: dict[str, Any], **gate_params: Any) -> dict[str, Any]:
    spec = {**spec, "nodes": [*spec["nodes"]]}
    spec["nodes"].insert(
        1, {"id": "gate", "type": "market_trend_filter", "params": gate_params}
    )
    return spec


@pytest.fixture
def settings(tmp_path: Path) -> SettingsStore:
    return SettingsStore(tmp_path / "settings.json")


@pytest.fixture
def ledger(tmp_path: Path):
    from swing_trader.autotrade.ledger import PaperLedger

    return PaperLedger(tmp_path / "ledger.db")
