"""IssueScoreNode — DART 공시 → LLM 판단(issue_judge) → score_issue (6c).

issue_judge·disclosure_source는 ExecutionContext 주입(claude -p 어댑터는 6c 후속).
테스트는 fake judge/disclosure로 LLM 없이 데이터 흐름·look-ahead만 검증.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory
from swing_trader.nodes.library.issue import IssueScoreNode


class _FakeDisclosureSource:
    def __init__(self, by_ticker):
        self._by = by_ticker
        self.calls: list = []

    def get_disclosures(self, tickers, start, end):
        self.calls.append((tuple(tickers), start, end))
        rows = []
        for t in tickers:
            for d in self._by.get(t, []):
                rows.append(
                    {"ticker": t, "rcept_dt": d[0], "report_nm": d[1], "rcept_no": d[2]}
                )
        return pd.DataFrame(
            rows, columns=["ticker", "rcept_dt", "report_nm", "rcept_no"]
        )


class _FakeJudge:
    def __init__(self, scores):
        self._scores = scores
        self.calls: list = []

    def score(self, ticker, reference_time, disclosures):
        self.calls.append((ticker, reference_time, len(disclosures)))
        return self._scores.get(ticker, 50)


def _input(tickers):
    return pd.DataFrame({"ticker": list(tickers)})


def test_metadata():
    assert IssueScoreNode.category == NodeCategory.SCORE
    assert IssueScoreNode.type_name == "issue_score"


def test_scores_from_judge_over_lookback_window():
    disc = _FakeDisclosureSource(
        {
            "005930": [(date(2024, 3, 15), "주요사항보고서(유상증자결정)", "r1")],
            "000660": [],  # 공시 없음
        }
    )
    judge = _FakeJudge({"005930": 85, "000660": 20})
    ctx = ExecutionContext(
        disclosure_source=disc, issue_judge=judge, reference_time=date(2024, 6, 1)
    )
    out = IssueScoreNode(IssueScoreNode.Params(lookback_days=90)).run(
        [_input(["005930", "000660"])], ctx
    )
    scores = dict(zip(out["ticker"], out["score_issue"]))
    assert scores["005930"] == 85
    assert scores["000660"] == 20
    # look-ahead: get_disclosures(ref-90일, ref)
    (_, start, end), = disc.calls
    assert end == date(2024, 6, 1)
    assert start == date(2024, 6, 1) - timedelta(days=90)
    # 입력 컬럼 보존 + score_issue 추가
    assert set(out.columns) == {"ticker", "score_issue"}


def test_requires_disclosure_source_and_judge():
    node = IssueScoreNode(IssueScoreNode.Params())
    with pytest.raises(RuntimeError):
        node.run(
            [_input(["005930"])], ExecutionContext(reference_time=date(2024, 6, 1))
        )


def test_empty_input_returns_empty():
    disc = _FakeDisclosureSource({})
    judge = _FakeJudge({})
    ctx = ExecutionContext(
        disclosure_source=disc, issue_judge=judge, reference_time=date(2024, 6, 1)
    )
    out = IssueScoreNode(IssueScoreNode.Params()).run([_input([])], ctx)
    assert len(out) == 0
    assert "score_issue" in out.columns
