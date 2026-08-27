"""AI 실행기(BacktestRunner)도 LLM 노드 어댑터를 받는다 — 사용자 실행과 동일 컨텍스트.

실측(2026-08-27): issue_score·news_score가 api/pipeline 경로에만 배선돼 AI의
run_backtest에서는 "requires ... ExecutionContext"로 죽었다 — 경로가 둘이면
안 된다는 backtest_runner 모듈 docstring의 바로 그 사고.
"""

import pandas as pd

from swing_trader.chat.backtest_runner import BacktestRunner
from swing_trader.run_history import RunHistory


class _NamesDS:
    def get_ticker_names(self, tickers):
        return pd.DataFrame(
            [{"ticker": t, "name": t} for t in tickers], columns=["ticker", "name"]
        )


class _FakeNews:
    def get_news(self, tickers, since_dt, until_dt):
        return pd.DataFrame(
            [{"ticker": "005930", "pub_date": since_dt, "title": "수주", "link": ""}],
            columns=["ticker", "pub_date", "title", "link"],
        )


class _FakeNewsJudge:
    def score(self, ticker, reference_time, news):
        return 66


def test_news_adapters_reach_execution_context(tmp_path):
    from swing_trader.nodes import PipelineSpec

    runner = BacktestRunner(
        data_source=_NamesDS(),
        run_history=RunHistory(),
        user_data_root=tmp_path,
        news_source=_FakeNews(),
        news_judge=_FakeNewsJudge(),
    )
    spec = PipelineSpec.model_validate({
        "nodes": [
            {"id": "src", "type": "custom_tickers_source",
             "params": {"tickers": ["005930"]}},
            {"id": "nw", "type": "news_score", "params": {"lookback_hours": 18}},
        ],
        "edges": [{"source": "src", "target": "nw"}],
        "reference_time": "2024-06-01",
    })
    rec = runner.run(spec, workspace="ai/news-test")
    assert rec.node_row_counts["nw"] == 1  # 어댑터 미관통이면 ValueError로 실패한다
