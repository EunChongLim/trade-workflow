"""chat 도구 테스트 공용 픽스처 — 노드 레지스트리 + 실제 스토어 조립."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from swing_trader.chat.backtest_runner import BacktestRunner
from swing_trader.chat.findings import FindingsReader
from swing_trader.chat.snapshots import WorkspaceSnapshotStore
from swing_trader.chat.tools import ChatToolService
from swing_trader.data_sources import DataSource
from swing_trader.nodes import PipelineSpec
from swing_trader.nodes.library import register_all_nodes
from swing_trader.nodes.registry import clear_registry
from swing_trader.run_history import RunHistory
from swing_trader.workspaces import WorkspaceStore

# 검증 기록(ADR·CONTEXT)은 저장소의 것이라 tmp_path가 아니라 실제 repo 경로를 가리킨다
# (user_data.py의 FindingsReader 조립과 같은 이유 — scratch_root와 형제 경로).
_REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _registry():
    clear_registry()
    register_all_nodes()
    yield
    clear_registry()


@pytest.fixture
def svc(tmp_path):
    actions: list[dict] = []
    service = ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=RunHistory(),
        scratch_root=tmp_path / "scratch",
        on_action=actions.append,
    )
    service._test_actions = actions  # 테스트 관찰용
    return service


# ── BacktestRunner용 fake DataSource + 실행 가능한 최소 스펙 ──────────────
#
# tests/nodes/library/test_backtest.py의 ``_FakeDataSource``를 그대로 옮겨온다
# (실제 KIS 호출 없이 get_ohlcv/get_business_days/get_ticker_names만 응답).
# BacktestRunner 테스트는 sim 어댑터가 아니라 "AI 실행기가 Pipeline을 실제로
# 완주시키는가"를 보므로, 여기 fake는 미구현 메서드를 raise NotImplementedError로
# 두어도 된다 — trade(mode=백테스트) 경로가 쓰지 않는 것들이다.


class _FakeDataSource(DataSource):
    """시뮬레이션이 필요로 하는 ohlcv/business_days/ticker_names만 응답하는 fake."""

    def __init__(
        self,
        ohlcv: pd.DataFrame | None = None,
        business_days: list[date] | None = None,
        names: dict[str, str] | None = None,
    ):
        self._ohlcv = ohlcv if ohlcv is not None else pd.DataFrame()
        self._business_days = business_days or []
        self._names = names or {}

    def get_ohlcv(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        df = self._ohlcv[self._ohlcv["ticker"].isin(tickers)].copy()
        if len(df) == 0:
            return df
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        return df[mask].reset_index(drop=True)

    def get_investor_net_buy(
        self, tickers: list[str], start: date, end: date
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_market_cap(
        self, tickers: list[str], reference_date: date | None = None
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_ticker_names(self, tickers: list[str]) -> pd.DataFrame:
        rows = [
            {"ticker": t, "name": self._names[t]} for t in tickers if t in self._names
        ]
        return pd.DataFrame(rows, columns=["ticker", "name"])

    def get_market_cap_size(
        self, tickers: list[str]
    ) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError

    def get_all_tickers(
        self, include_kosdaq: bool, reference_date: date | None = None
    ) -> pd.DataFrame:
        raise NotImplementedError

    def get_business_days(self, start: date, end: date) -> list[date]:
        return [d for d in self._business_days if start <= d <= end]


def _make_ohlcv(
    ticker: str,
    dates: list[date],
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ticker": ticker,
                "date": pd.Timestamp(d),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": 1000,
            }
            for d, o, h, lo, c in zip(dates, opens, highs, lows, closes)
        ]
    )


_BACKTEST_DAYS = [
    date(2024, 1, 2),
    date(2024, 1, 3),
    date(2024, 1, 4),
    date(2024, 1, 5),
    date(2024, 1, 8),
    date(2024, 1, 9),
    date(2024, 1, 10),
]


@pytest.fixture
def fake_data_source() -> _FakeDataSource:
    """005930 한 종목 · 7영업일 완만한 상승 — 진입/보유청산이 실제로 도는 최소 데이터."""
    ohlcv = _make_ohlcv(
        "005930",
        _BACKTEST_DAYS,
        opens=[100, 101, 102, 103, 104, 105, 106],
        highs=[101, 102, 103, 104, 105, 106, 107],
        lows=[99, 100, 101, 102, 103, 104, 105],
        closes=[100, 101, 102, 103, 104, 105, 106],
    )
    return _FakeDataSource(
        ohlcv=ohlcv, business_days=_BACKTEST_DAYS, names={"005930": "삼성전자"}
    )


@pytest.fixture
def simple_backtest_spec() -> PipelineSpec:
    """custom_tickers_source → trade(mode=백테스트) — 실제로 완주하는 최소 스펙.

    ``start_date``/``end_date``가 있어야 ``run_history.backtest_period``가
    구간을 읽어 in_sample_repeat을 센다 (run_history.py의 ``_next_experiment_locked``).
    """
    return PipelineSpec.model_validate(
        {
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
                        "start_date": "2024-01-02",
                        "end_date": "2024-01-10",
                        "max_positions": 1,
                        "hold_days": 3,
                    },
                },
            ],
            "edges": [{"source": "src", "target": "bt"}],
        }
    )


# ── run_backtest 도구용 픽스처 (Task 4) ────────────────────────────────────
#
# svc(23행)와 같은 조립이되 BacktestRunner를 붙인다 — run_backtest가 실행기
# 없이 거부만 하는 경로가 아니라 실제로 완주하는 경로까지 테스트해야 하므로.


@pytest.fixture
def actions() -> list[dict]:
    """svc_with_runner의 on_action이 쌓는 행동 이벤트 관찰용 리스트."""
    return []


@pytest.fixture
def svc_with_runner(tmp_path, fake_data_source, actions) -> ChatToolService:
    run_history = RunHistory()
    return ChatToolService(
        workspaces=WorkspaceStore(tmp_path / "ws"),
        snapshots=WorkspaceSnapshotStore(tmp_path / "snap"),
        run_history=run_history,
        scratch_root=tmp_path / "scratch",
        on_action=actions.append,
        backtest_runner=BacktestRunner(
            data_source=fake_data_source,
            run_history=run_history,
            user_data_root=tmp_path,
        ),
        findings=FindingsReader(
            docs_root=_REPO_ROOT / "docs", context_file=_REPO_ROOT / "CONTEXT.md"
        ),
    )


@pytest.fixture
def saved_ai_spec(svc_with_runner, simple_backtest_spec) -> PipelineSpec:
    """ai/exp-1에 미리 저장된 백테스트 스펙 — run_backtest가 캔버스 참조로 찾는다."""
    svc_with_runner.write_workspace(
        "ai", "exp-1", simple_backtest_spec.model_dump(mode="json")
    )
    return simple_backtest_spec


@pytest.fixture
def saved_ai_spec_other_period(svc_with_runner) -> PipelineSpec:
    """ai/exp-2에 저장된 스펙 — saved_ai_spec과 구간(start/end)만 다르다.

    compare_runs의 period_note(구간 다른 비교 경고)가 진짜 다른 구간에서만
    뜨는지 보려면, 나머지는 전부 같고 구간만 다른 대조군이 필요하다.
    """
    spec = PipelineSpec.model_validate(
        {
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
                        "start_date": "2024-01-03",
                        "end_date": "2024-01-09",
                        "max_positions": 1,
                        "hold_days": 3,
                    },
                },
            ],
            "edges": [{"source": "src", "target": "bt"}],
        }
    )
    svc_with_runner.write_workspace("ai", "exp-2", spec.model_dump(mode="json"))
    return spec


@pytest.fixture
def saved_paper_spec(svc_with_runner) -> PipelineSpec:
    """ai/paper에 저장된 mode=실테스트 스펙 — AI 실행기가 거부해야 하는 경로."""
    spec = PipelineSpec.model_validate(
        {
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
                        "mode": "실테스트",
                        "start_date": "2024-01-02",
                        "end_date": "2024-01-10",
                        "max_positions": 1,
                        "hold_days": 3,
                        # write_workspace의 Pipeline 검증이 mode=실테스트에도
                        # 청산 규칙 최소 1개를 요구한다 (trade.py 230행) —
                        # 저장 자체가 막히면 "거부 경로" 테스트를 못 쓴다.
                        "stop_loss_pct": 3.0,
                    },
                },
            ],
            "edges": [{"source": "src", "target": "bt"}],
        }
    )
    svc_with_runner.write_workspace("ai", "paper", spec.model_dump(mode="json"))
    return spec
