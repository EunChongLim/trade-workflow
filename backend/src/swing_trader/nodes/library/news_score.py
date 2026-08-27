"""NewsScoreNode — Naver 뉴스 → LLM 판단(news_judge) → score_news (6b).

종목의 최근 ``lookback_hours`` 시간 뉴스를 LLM(``news_judge``)이 판단해 점수화.
``news_source``(Naver API 어댑터)와 ``news_judge``(LLM 판단기)는 ExecutionContext에서
duck-typed 주입(테스트는 fake). ADR 0009 캐시 패턴 계승 — 같은 입력 재실행 시 LLM 재호출 금지.
``issue_score``(DART 공시)와 OR/AND 조합 가능하도록 독립 노드로 분리.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
from pydantic import Field

from ..base import ALL_TIMEFRAMES, ExecutionContext, ParamsBase, ScoreNode


class NewsScoreParams(ParamsBase):
    lookback_hours: int = Field(
        default=18,
        ge=1,
        description=(
            "기준 시점 직전 N시간 뉴스를 LLM 판단 입력으로 (단타 기준). "
            "기본 18시간 = 전일 장마감(15:30) 후 ~ 당일 장 시작(09:00) 전 커버."
        ),
    )


class NewsScoreNode(ScoreNode):
    """종목의 최근 N시간 뉴스(Naver)를 LLM(``news_judge``)이 판단해 ``score_news``.

    ``news_source.get_news(종목, ref−N시간, ref)`` → 종목별 기사 → ``news_judge.score``
    → ``score_news``(0~100). 둘 다 ExecutionContext duck-typed 주입(``news_source``/
    ``news_judge``). 어느 한 쪽이 없으면 명확히 거부(ValueError). 뉴스 없음 = 50(중립).
    LLM 재호출은 ``news_judge`` 캐시가 차단(ADR 0009).
    """

    type_name = "news_score"
    display_name = "뉴스 점수 (LLM)"
    supported_timeframes = ALL_TIMEFRAMES
    data_timeframe = "D"
    Params = NewsScoreParams

    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        news_source = getattr(context, "news_source", None)
        news_judge = getattr(context, "news_judge", None)
        if news_source is None or news_judge is None:
            raise ValueError(
                f"{self.type_name} requires news_source + news_judge "
                "via ExecutionContext"
            )

        out = df.copy()
        if len(df) == 0:
            out["score_news"] = pd.Series(dtype="float64")
            return out

        tickers = df["ticker"].tolist()
        today = context.now()
        until_dt = datetime(today.year, today.month, today.day)
        since_dt = until_dt - timedelta(hours=self.params.lookback_hours)
        news = news_source.get_news(tickers, since_dt, until_dt)

        scores: dict[str, float] = {}
        for ticker in tickers:
            tdf = news[news["ticker"] == ticker]
            scores[ticker] = news_judge.score(ticker, today, tdf)

        out["score_news"] = out["ticker"].map(scores).astype("float64")
        return out
