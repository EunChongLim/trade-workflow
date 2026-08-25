"""IssueScoreNode — DART 공시 → LLM 판단(issue_judge) → score_issue (6c, 설계 §3.3).

종목의 "의미있는 이슈"(증자·합병·악재 등)를 LLM이 판단해 점수화. ``disclosure_source``
(DART 공시, 6a)와 ``issue_judge``(LLM 판단 어댑터, claude -p)는 ExecutionContext 주입
(테스트는 fake). look-ahead: 공시 접수일 ≤ reference_time. 결정성은 issue_judge 캐시가
담당(6c 어댑터). 뉴스(6b)는 백테스트 제외 — 실테스트에서 추가.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, ParamsBase, ScoreNode


class IssueScoreParams(ParamsBase):
    lookback_days: int = Field(
        default=90,
        ge=1,
        description=(
            "기준 시점 직전 N일 공시를 LLM 판단 입력으로 (look-ahead 윈도). "
            "증자·합병 등 이슈의 주가 영향 기간 — 임시값 → 2차 최적화."
        ),
    )


class IssueScoreNode(ScoreNode):
    """종목의 DART 공시(직전 ``lookback_days``)를 LLM(``issue_judge``)이 판단해 ``score_issue``.

    ``disclosure_source.get_disclosures(종목, ref−N, ref)`` → 종목별 공시 → ``issue_judge.score``
    → ``score_issue``(0~100). 둘 다 ExecutionContext 주입(``data_source`` 패턴; claude -p
    어댑터는 6c 후속, 테스트는 fake judge로 LLM 없이 검증). look-ahead: 접수일 ≤ ref
    (``end=ref``). 결정성·재실행 비용은 ``issue_judge`` 캐시가 담당.
    """

    type_name = "issue_score"
    display_name = "이슈 점수 (LLM)"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = IssueScoreParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        if context.disclosure_source is None or context.issue_judge is None:
            raise RuntimeError(
                f"{self.type_name} requires disclosure_source + issue_judge "
                "via ExecutionContext"
            )

        out = df.copy()
        if len(df) == 0:
            out["score_issue"] = pd.Series(dtype="float64")
            return out

        tickers = df["ticker"].tolist()
        today = context.now()
        start = today - timedelta(days=self.params.lookback_days)
        disclosures = context.disclosure_source.get_disclosures(tickers, start, today)

        scores: dict[str, float] = {}
        for ticker in tickers:
            tdf = disclosures[disclosures["ticker"] == ticker]
            scores[ticker] = context.issue_judge.score(ticker, today, tdf)

        out["score_issue"] = out["ticker"].map(scores).astype("float64")
        return out
