"""POST /pipeline/run 테스트 — 정상 케이스. 에러 매핑은 test_errors.py."""

from datetime import date

import pandas as pd
import pytest
from starlette.websockets import WebSocketDisconnect

from swing_trader.data_sources import DataSource
from swing_trader.dependencies import (
    get_data_source,
    get_news_judge,
    get_news_source,
    get_disclosure_source,
    get_issue_judge,
    get_ledger,
    get_trade_client,
)
from swing_trader.main import app


class _FakeDataSource(DataSource):
    """3-노드 통합 시나리오: 005930은 박스권 돌파, 000660은 미돌파."""

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
            ]
        )

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:  # pragma: no cover
        raise NotImplementedError

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        dates = ["2026-05-10", "2026-05-11", "2026-05-12", "2026-05-13", "2026-05-14"]
        rows = []
        if "005930" in tickers:
            rows.extend(
                {
                    "ticker": "005930",
                    "date": pd.Timestamp(d),
                    "open": c,
                    "high": c + 2,
                    "low": c - 2,
                    "close": c,
                    "volume": 0,
                }
                for d, c in zip(dates, [90, 95, 100, 98, 110])
            )
        if "000660" in tickers:
            rows.extend(
                {
                    "ticker": "000660",
                    "date": pd.Timestamp(d),
                    "open": c,
                    "high": c + 2,
                    "low": c - 2,
                    "close": c,
                    "volume": 0,
                }
                for d, c in zip(dates, [200, 210, 215, 208, 211])
            )
        return pd.DataFrame(rows)


@pytest.fixture
def fake_data_source():
    fake = _FakeDataSource()
    app.dependency_overrides[get_data_source] = lambda: fake
    yield fake
    app.dependency_overrides.clear()


def test_post_pipeline_run_with_empty_spec_returns_empty_result(client):
    response = client.post("/pipeline/run", json={"nodes": [], "edges": []})
    assert response.status_code == 200
    data = response.json()
    assert data["node_results"] == {}
    assert data["terminal_node_ids"] == []


def test_post_pipeline_run_executes_three_node_scenario(client, fake_data_source):
    payload = {
        "nodes": [
            {"id": "src", "type": "all_market_source", "params": {}},
            {
                "id": "flt",
                "type": "box_breakout_filter",
                "params": {"box_period": 3, "breakout_pct": 5.0},
            },
            {"id": "out", "type": "result_list", "params": {}},
        ],
        "edges": [
            {"source": "src", "target": "flt"},
            {"source": "flt", "target": "out"},
        ],
        "reference_time": "2026-05-14",
    }
    response = client.post("/pipeline/run", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["terminal_node_ids"] == ["out"]

    out_rows = data["node_results"]["out"]
    tickers = [row["ticker"] for row in out_rows]
    assert tickers == ["005930"]


# ─────────────────────────────────────────────────────────────────────
# WebSocket /ws/pipeline/run — date 컬럼 직렬화 회귀
#
# Backtest 결과의 entry_date/exit_date는 Python date 객체. WS done 이벤트가
# 이를 JSON으로 직렬화하지 못하면 연결이 끊겨 프론트가 "실행 중"에 고착된다
# (유닛 테스트가 WS 직렬화 경로를 안 타서 놓쳤던 버그).
# ─────────────────────────────────────────────────────────────────────


class _BacktestWsDataSource(DataSource):
    """custom_tickers_source 이름 + backtest 시뮬레이션용 ohlcv/business_days."""

    def get_ohlcv(self, tickers, start, end):
        if "005930" not in tickers:
            return pd.DataFrame(
                columns=["ticker", "date", "open", "high", "low", "close", "volume"]
            )
        rows = [
            {
                "ticker": "005930",
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": 1000,
            }
            for d, o, h, lo, c in zip(
                [date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)],
                [100.0, 102.0, 104.0],
                [103.0, 105.0, 107.0],
                [99.0, 101.0, 103.0],
                [101.0, 103.0, 106.0],
            )
        ]
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_ticker_names(self, tickers):
        return pd.DataFrame(
            [{"ticker": t, "name": "삼성전자"} for t in tickers if t == "005930"],
            columns=["ticker", "name"],
        )

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        days = [date(2025, 1, 5), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)]
        return [d for d in days if start <= d <= end]


@pytest.fixture
def ws_backtest_data_source():
    fake = _BacktestWsDataSource()
    prev = getattr(app.state, "data_source", None)
    app.state.data_source = fake
    yield fake
    app.state.data_source = prev


def _drain_ws(ws) -> list[dict]:
    events: list[dict] = []
    try:
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev.get("type") in ("done", "cancelled", "fatal"):
                break
    except WebSocketDisconnect:
        pass
    return events


def test_ws_backtest_done_serializes_date_columns(client, ws_backtest_data_source):
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2025-01-05",
                    "end_date": "2025-01-08",
                    "max_positions": 1,
                    "hold_days": 2,
                },
            },
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2025-01-05",
    }

    with client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": spec})
        events = _drain_ws(ws)

    types = [e["type"] for e in events]
    # done 이벤트가 도착해야 함 (직렬화 실패로 연결이 끊기면 안 됨)
    assert "done" in types, f"no done event; got {types}"
    done = next(e for e in events if e["type"] == "done")
    rows = done["result"]["node_results"]["bt"]
    assert len(rows) == 1
    row = rows[0]
    assert row["ticker"] == "005930"
    # date 컬럼이 ISO 문자열로 직렬화되어야 함 (raw date면 JSON 직렬화 불가)
    assert row["entry_date"] == "2025-01-06"
    assert row["exit_date"] == "2025-01-08"


# ─────────────────────────────────────────────────────────────────────
# S3 운영 seam — 실테스트가 HTTP → Depends(get_trade_client/get_ledger)
# → ExecutionContext → TradeNode._run_paper로 ledger를 관통하는가.
# (TDD 단위는 fake를 TradeNode에 직접 주입 — DI 배선은 이 테스트가 검증.
# 미관통이면 "ledger 필요" NodeContractError로 500.)
# ─────────────────────────────────────────────────────────────────────


class _ApiFakeTradeClient:
    def __init__(self):
        self.orders: list = []

    def inquire_balance(self):
        return []

    def inquire_cash_balance(self):
        # ADR 0005 §sizing: equity 1M / max_positions=5 → 200k 할당
        return {"cash": 1_000_000.0, "equity": 1_000_000.0}

    def has_order_today(self, ticker) -> bool:
        return False

    def order_cash_buy(self, ticker, qty):
        self.orders.append((ticker, qty))
        return {"rt_cd": "0", "output": {"ODNO": "0009999999"}}

    def inquire_order_fill(self, order_no):
        return {
            "order_no": order_no, "filled_qty": 2,
            "avg_price": 70000.0, "status": "filled",
        }


class _ApiFakeLedger:
    def __init__(self):
        self._o: set = set()
        self._d: set = set()

    def was_ordered(self, trade_date, ticker) -> bool:
        return (trade_date.isoformat(), ticker) in self._o

    def has_open_intent(self, ticker) -> bool:
        return False

    def record_order(self, trade_date, ticker, side, qty, no, status) -> None:
        self._o.add((trade_date.isoformat(), ticker))

    def is_trade_day_processed(self, trade_date) -> bool:
        return trade_date.isoformat() in self._d

    def mark_trade_day_processed(self, trade_date) -> None:
        self._d.add(trade_date.isoformat())


class _PaperApiDS:
    """실테스트 DI 검증 전용 — get_ticker_names + D 종가 OHLCV 응답."""

    def get_ticker_names(self, tickers):
        return pd.DataFrame(
            [{"ticker": t, "name": ""} for t in tickers], columns=["ticker", "name"]
        )

    def get_ohlcv(self, tickers, start, end):
        return pd.DataFrame(
            [
                {
                    "ticker": t, "date": pd.Timestamp(start),
                    "open": 100.0, "high": 100.0, "low": 100.0,
                    "close": 100.0, "volume": 0,
                }
                for t in tickers
            ]
        )

    def get_investor_net_buy(self, tickers, start, end):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap(self, tickers, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_market_cap_size(self, tickers):  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(self, include_kosdaq, reference_date=None):  # pragma: no cover
        raise NotImplementedError

    def get_business_days(self, start, end):  # pragma: no cover
        raise NotImplementedError


def test_paper_mode_threads_ledger_through_real_http_di(client):
    # ADR 0005 §sizing: equity 1M / max_positions=10 = 100k 할당, 단가 100 → 1000주.
    tc = _ApiFakeTradeClient()
    led = _ApiFakeLedger()
    ds = _PaperApiDS()
    app.dependency_overrides[get_trade_client] = lambda: tc
    app.dependency_overrides[get_ledger] = lambda: led
    app.dependency_overrides[get_data_source] = lambda: ds
    try:
        payload = {
            "nodes": [
                {
                    "id": "src",
                    "type": "custom_tickers_source",
                    "params": {"tickers": ["005930"]},
                },
                {
                    "id": "tr",
                    "type": "trade",
                    "params": {
                        "mode": "실테스트", "max_positions": 10,
                        "commission_pct": 0.0, "take_profit_pct": 9.0,
                    },
                },
            ],
            "edges": [{"source": "src", "target": "tr"}],
            "reference_time": "2026-05-19",
        }
        resp = client.post("/pipeline/run", json=payload)
        assert resp.status_code == 200, resp.text
        rows = resp.json()["node_results"]["tr"]
        assert len(rows) == 1
        assert rows[0]["action"] == "진입" and rows[0]["ticker"] == "005930"
        assert tc.orders == [("005930", 1000)]
        # 실 DI seam 관통 증거 (미관통이면 ledger 필요 에러로 500)
        assert led.was_ordered(date(2026, 5, 19), "005930") is True
    finally:
        app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────────────
# RunHistory 배선 — POST·WS 양 경로가 실행 결과를 app.state.run_history에 기록
# ─────────────────────────────────────────────────────────────────────


def test_post_run_records_into_run_history(client, stores):
    """POST /pipeline/run 성공 후 run_history.latest(0)에 기록이 남아야 한다."""
    payload = {
        "nodes": [],
        "edges": [],
    }
    res = client.post("/pipeline/run", json=payload)
    assert res.status_code == 200
    history = stores.run_history
    assert history.latest(0) is not None


def test_ws_run_records_into_run_history(client, stores, ws_backtest_data_source):
    """WS /ws/pipeline/run done 이벤트 이후 run_history에 기록이 남아야 한다."""
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2025-01-05",
                    "end_date": "2025-01-08",
                    "max_positions": 1,
                    "hold_days": 2,
                },
            },
        ],
        "edges": [{"source": "src", "target": "bt"}],
        "reference_time": "2025-01-05",
    }

    with client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": spec})
        _drain_ws(ws)

    history = stores.run_history
    assert history.latest(0) is not None
    assert history.latest(0).trade_summaries[0]["node_id"] == "bt"
    # metrics 실계약: sim_adapter가 거래 행에 metrics 컬럼을 넣는다는 계약 고정.
    # 이 spec(단일 종목, hold_days=2)은 발굴→진입→청산 1건을 만들므로
    # metrics는 비어있지 않은 dict(total_return, win_rate 등 포함)여야 한다.
    summary = history.latest(0).trade_summaries[0]
    assert "metrics" in summary
    assert isinstance(summary["metrics"], dict) and len(summary["metrics"]) > 0


def test_failed_run_not_recorded_in_run_history(client, stores):
    """검증 실패(unknown node type) 실행은 RunHistory에 기록되지 않는다."""
    # 직전 성공 실행 기록 수를 먼저 고정
    history = stores.run_history
    before_count = sum(1 for i in range(10) if history.latest(i) is not None)

    # 존재하지 않는 노드 타입 → PipelineValidationError → 400
    payload = {"nodes": [{"id": "n1", "type": "nonexistent_node_type_xyz"}], "edges": []}
    res = client.post("/pipeline/run", json=payload)
    assert res.status_code == 400

    # 기록 수가 늘지 않아야 한다
    after_count = sum(1 for i in range(10) if history.latest(i) is not None)
    assert after_count == before_count


# ─────────────────────────────────────────────────────────────────────
# 캔버스 키(workspace) 바인딩 — POST 쿼리 파라미터·WS 첫 메시지의
# workspace가 RunHistory 기록에 바인딩된다 (캔버스 스코프화 스펙 §1).
# 값 검증은 하지 않는다(None 허용) — 형식 검증은 채팅 도구 경로의 몫.
# (run_history는 conftest의 client 픽스처가 인메모리로 격리)
# ─────────────────────────────────────────────────────────────────────


def test_ws_run_records_workspace(client, stores, ws_backtest_data_source):
    """WS 첫 메시지의 workspace가 RunHistory에 바인딩된다."""
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            }
        ],
        "edges": [],
    }
    with client.websocket_connect("/ws/pipeline/run") as ws:
        ws.send_json({"spec": spec, "workspace": "user/gc"})
        events = _drain_ws(ws)
    types = [e["type"] for e in events]
    assert "done" in types, f"no done event; got {types}"
    rec = stores.run_history.latest(0)
    assert rec is not None
    assert rec.workspace == "user/gc"


def test_post_run_records_workspace_query_param(client, stores, ws_backtest_data_source):
    """POST ?workspace= 쿼리 파라미터가 RunHistory에 바인딩된다."""
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            }
        ],
        "edges": [],
    }
    res = client.post("/pipeline/run?workspace=draft", json=spec)
    assert res.status_code == 200
    assert stores.run_history.latest(0).workspace == "draft"


def test_issue_score_threads_disclosure_and_judge_through_http_di(client):
    # ⑥ seam — IssueScoreNode가 Depends(get_disclosure_source/get_issue_judge)
    # → ExecutionContext로 둘을 받는가. 미관통이면 "requires ... ExecutionContext" 500.
    class _NamesDS:
        def get_ticker_names(self, tickers):
            return pd.DataFrame(
                [{"ticker": t, "name": t} for t in tickers],
                columns=["ticker", "name"],
            )

    class _FakeDisc:
        def get_disclosures(self, tickers, start, end):
            return pd.DataFrame(
                [
                    {
                        "ticker": "005930",
                        "rcept_dt": date(2024, 3, 15),
                        "report_nm": "유상증자결정",
                        "rcept_no": "r1",
                    }
                ],
                columns=["ticker", "rcept_dt", "report_nm", "rcept_no"],
            )

    class _FakeJudge:
        def score(self, ticker, reference_time, disclosures):
            return 88

    app.dependency_overrides[get_data_source] = lambda: _NamesDS()
    app.dependency_overrides[get_disclosure_source] = lambda: _FakeDisc()
    app.dependency_overrides[get_issue_judge] = lambda: _FakeJudge()
    try:
        payload = {
            "nodes": [
                {
                    "id": "src",
                    "type": "custom_tickers_source",
                    "params": {"tickers": ["005930"]},
                },
                {"id": "iss", "type": "issue_score", "params": {"lookback_days": 90}},
            ],
            "edges": [{"source": "src", "target": "iss"}],
            "reference_time": "2024-06-01",
        }
        resp = client.post("/pipeline/run", json=payload)
        assert resp.status_code == 200, resp.text
        rows = resp.json()["node_results"]["iss"]
        assert rows[0]["score_issue"] == 88  # DI seam 관통 (미관통이면 None judge → 500)
    finally:
        app.dependency_overrides.clear()


def test_news_score_threads_source_and_judge_through_http_di(client):
    # 6b seam — NewsScoreNode가 Depends(get_news_source/get_news_judge)
    # → ExecutionContext로 둘을 받는가. 미관통이면 "requires ... ExecutionContext" 500
    # (실측: 노드 빌드 잡이 만든 노드가 배선 없이는 실행 불가였다, 2026-08-27).
    class _NamesDS:
        def get_ticker_names(self, tickers):
            return pd.DataFrame(
                [{"ticker": t, "name": t} for t in tickers],
                columns=["ticker", "name"],
            )

    class _FakeNews:
        def get_news(self, tickers, since_dt, until_dt):
            return pd.DataFrame(
                [{
                    "ticker": "005930",
                    "pub_date": since_dt,
                    "title": "대규모 수주",
                    "link": "http://x",
                }],
                columns=["ticker", "pub_date", "title", "link"],
            )

    class _FakeNewsJudge:
        def score(self, ticker, reference_time, news):
            return 77

    app.dependency_overrides[get_data_source] = lambda: _NamesDS()
    app.dependency_overrides[get_news_source] = lambda: _FakeNews()
    app.dependency_overrides[get_news_judge] = lambda: _FakeNewsJudge()
    try:
        payload = {
            "nodes": [
                {
                    "id": "src",
                    "type": "custom_tickers_source",
                    "params": {"tickers": ["005930"]},
                },
                {"id": "nw", "type": "news_score", "params": {"lookback_hours": 18}},
            ],
            "edges": [{"source": "src", "target": "nw"}],
            "reference_time": "2024-06-01",
        }
        resp = client.post("/pipeline/run", json=payload)
        assert resp.status_code == 200, resp.text
        rows = resp.json()["node_results"]["nw"]
        assert rows[0]["score_news"] == 77
    finally:
        app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────────────
# POST /pipeline/cache-coverage — 실행 전 OHLCV 캐시 사전 점검 (이슈 02,
# 스펙 2026-06-12 §5). 로컬 메타 검사만 — KIS 호출 0.
# (client 픽스처의 data_source 교체는 다음 client startup의 lifespan이 재설정)
# ─────────────────────────────────────────────────────────────────────


def test_cache_coverage_endpoint_custom_tickers(client, tmp_path):
    from swing_trader.data_sources.cached import CachedDataSource

    # client 픽스처의 data_source를 CachedDataSource로 감싸 coverage 지원 활성화
    client.app.state.data_source = CachedDataSource(
        base=client.app.state.data_source, cache_dir=tmp_path
    )
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930", "000660"]},
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2024-01-01",
                    "end_date": "2024-03-31",
                    "max_positions": 5,
                    "stop_loss_pct": 0.05,
                },
            },
        ],
        "edges": [{"source": "src", "target": "bt"}],
    }
    res = client.post("/pipeline/cache-coverage", json=spec)
    assert res.status_code == 200
    body = res.json()
    assert body["checkable"] is True
    assert body["total"] == 2
    assert body["missing"] == 2  # 빈 캐시 디렉토리 — 전부 miss


def test_cache_coverage_not_checkable_without_backtest_trade(client):
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            }
        ],
        "edges": [],
    }
    res = client.post("/pipeline/cache-coverage", json=spec)
    assert res.status_code == 200
    assert res.json()["checkable"] is False


def test_cache_coverage_tolerates_malformed_dates(client):
    """편집 중 비정형 날짜는 500이 아니라 checkable=False로 조용히 비켜선다."""
    spec = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            },
            {
                "id": "bt",
                "type": "trade",
                "params": {
                    "mode": "백테스트",
                    "start_date": "2024-13-99",
                    "end_date": "nope",
                    "max_positions": 5,
                    "stop_loss_pct": 0.05,
                },
            },
        ],
        "edges": [{"source": "src", "target": "bt"}],
    }
    res = client.post("/pipeline/cache-coverage", json=spec)
    assert res.status_code == 200
    assert res.json()["checkable"] is False
