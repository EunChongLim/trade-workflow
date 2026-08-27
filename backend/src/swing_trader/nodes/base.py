from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pandas as pd
from pydantic import BaseModel, ConfigDict

from .errors import NodeContractError

if TYPE_CHECKING:
    from swing_trader.data_sources import DataSource

TICKER_COLUMN = "ticker"

#: 스키마가 선언하는 전체 봉 단위 (pipeline.Timeframe Literal과 1:1 — 계약
#: 테스트가 지킨다). 노드의 ``supported_timeframes`` 선언용 상수.
ALL_TIMEFRAMES: frozenset[str] = frozenset({"D", "5m", "15m", "30m", "60m"})


@dataclass(frozen=True)
class ExecutionContext:
    """Pipeline 실행 시 모든 노드에 전달되는 컨텍스트.

    ``reference_time``은 모든 노드의 "기준 시점" — Live 모드에서는 ``None``(``date.today()``로
    해석), Backtest 모드에서는 메타 노드가 과거 여러 값으로 제어. Look-ahead bias 방지의
    핵심: 시점 t의 노드 실행 시 시점 t 이전 데이터만 사용해야 한다 ([ADR 0001]).

    ``cancel_event``는 협력적 중단을 위한 ``threading.Event``. Pipeline이
    ``_execute_node``에서 노드 워커 스레드의 진행 sink에 이 이벤트를 실어
    바인딩하고, 깊은 호출부(DataSource 종목 루프, 메타 노드 시점 순회 등)는
    ``nodes.progress``의 ``report_progress`` / ``raise_if_cancelled`` 단일
    채널로 협력적 중단된다 ([ADR 0001] 메타 노드 포함 모든 노드 공통).
    """

    data_source: DataSource | None = None
    reference_time: date | None = None
    cancel_event: threading.Event | None = None
    # Phase 2 모의 주문 클라이언트 (TradeNode 실테스트, ADR 0005/0006).
    # 데이터(data_source)와 분리된 별도 클라이언트 — duck-typed(주입/lifespan).
    trade_client: object | None = None
    # Phase 2 로컬 원장 (TradeNode 실테스트 멱등·자가치유, ADR 0005 개정 S3).
    # 진실 아님 — 주문 의도·처리한 거래일만. trade_client와 대칭 duck-typed.
    ledger: object | None = None
    # ADR 0008 슬라이스 1: Trade 메타노드(엔진)가 역할 sub-pipeline에 주입하는
    # 상태. watchlist=관심종목 풀(로컬 진실), positions=보유(KIS 잔고 진실).
    # 노드는 stateless 유지 — Watchlist/PositionsSourceNode가 이 필드를 방출한다.
    watchlist: tuple[dict, ...] | None = None
    positions: tuple[dict, ...] | None = None
    # ⑥ LLM 이슈 노드 (jeonhwang-llm-issue, 설계 §3.3): DART 공시 소스 +
    # LLM 판단 어댑터. data_source/trade_client/ledger와 동일 duck-typed 주입
    # 채널. IssueScoreNode가 disclosure_source.get_disclosures + issue_judge.score
    # 를 호출한다(claude -p 어댑터는 6c 후속). 노드는 stateless 유지.
    disclosure_source: object | None = None
    issue_judge: object | None = None
    # 6b 뉴스 노드 — Naver 뉴스 어댑터 + LLM 판단기 (issue와 동일 주입 채널).
    # NewsScoreNode가 news_source.get_news + news_judge.score를 호출한다.
    news_source: object | None = None
    news_judge: object | None = None
    # 이슈 14 D항 — **현재 사용자의 데이터 루트**(`.cache/users/<id>`).
    # 파일을 쓰는 노드(excel_download·discovery_persist)의 경계이자, 발굴 DB가
    # 어느 사용자 것인지의 유일한 답. None이면 사용자 컨텍스트가 없는 호출
    # (엔진 직접 사용·스크립트·자동매매 스케줄러) — 예전 동작 그대로다.
    # API·WS 파이프라인 경로는 항상 채운다(tests/api/test_output_sandbox.py).
    user_data_root: Path | None = None
    # 이슈 15 C항 — **실행 주체가 소유자인가**. 거래 평면(mode=실테스트/실운영)은
    # 소유자만 돌릴 수 있다: 소유자의 KIS 모의계좌에 실제 주문이 나가는 자리이고,
    # 계좌는 `.env` 한 벌뿐이라 "누가 눌렀든 소유자 계좌"다 (PRD 경계).
    #
    # 3-값인 것이 계약이다. ``None``은 "사용자 컨텍스트가 없는 호출"이고, 그건
    # 곧 소유자 본인의 자동화다 — EOD 스케줄러·스크립트·엔진 직접 사용.
    # ``user_data_root``와 같은 규약(=예전 동작 그대로)이라 기존 배선이 조용히
    # 막히지 않는다. 막히는 것은 ``False``, 즉 **로그인한 멤버**뿐이다.
    # API·WS 파이프라인 경로는 항상 True/False로 채운다.
    actor_is_owner: bool | None = None
    # 발굴/발주 분리 (ADR 0005 개정 2026-08-18) — **주문을 지금 낼 것인가,
    # 의도로 적을 것인가**.
    #
    # 무인 발굴 잡은 KST 15:40에 *확정 일봉*으로 판정해야 하고, 시장가 주문은
    # 정규장(~15:30) 안에서만 낼 수 있다. 한 실행이 둘을 동시에 만족할 수
    # 없으므로 판정과 발주를 두 잡으로 가른다: 발굴 잡은 ``True``로 돌아
    # 원장에 ``pending`` 의도만 적고, 익일 개장 직후 발주 잡이 그 의도를
    # 집행한다. 백테스트 기본값 ``entry_rule="next_day_open"``과 시점이
    # 맞아떨어지는 것이 이 분리의 부수효과가 아니라 목적이다.
    #
    # 기본 ``False`` = 예전 동작(캔버스 수동 실행·HITL) 그대로.
    defer_orders: bool = False
    # ── 봉 단위 실행 컨텍스트 (ADR 0014 S4) — additive, 기본 = 일봉 그대로 ──
    # timeframe: 이 실행의 봉 단위 (PipelineSpec.timeframe이 원천, 엔진/실행기가
    # 주입). "D"면 모든 기존 동작 불변.
    timeframe: str = "D"
    # reference_ts: intraday의 기준 봉 종료 시각(naive KST). 타점/청산 sub-
    # pipeline에 엔진이 주입한다. reference_time(date)은 불변 계약 — 이 필드는
    # 그 아래의 봉 해상도 추가 정보다. D에서는 None.
    reference_ts: datetime | None = None

    def now(self) -> date:
        """기준 시점 — ``reference_time`` 우선, 없으면 ``date.today()`` (Live 모드)."""
        return self.reference_time if self.reference_time is not None else date.today()

    def with_cancel_event(
        self, cancel_event: threading.Event | None
    ) -> "ExecutionContext":
        return replace(self, cancel_event=cancel_event)


def _require_ticker_column(df: pd.DataFrame, *, type_name: str, role: str) -> None:
    if TICKER_COLUMN not in df.columns:
        raise NodeContractError(
            type_name=type_name,
            message=f"{role} DataFrame missing required '{TICKER_COLUMN}' column",
        )


class NodeCategory(str, Enum):
    SOURCE = "source"
    FILTER = "filter"
    SCORE = "score"
    COMBINE = "combine"
    OUTPUT = "output"
    META = "meta"
    LIQUIDATION = "liquidation"


class ParamsBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Node(ABC):
    """모든 노드의 추상 부모. 일반 노드(RegularNode)와 메타 노드(MetaNode)로 갈린다.

    카테고리 베이스(SourceNode/FilterNode/...)가 ``category``, ``min_inputs``,
    ``max_inputs``를 고정한다. 구현체는 ``type_name``과 ``display_name``,
    필요하면 ``Params``를 세팅한다.
    """

    type_name: ClassVar[str]
    display_name: ClassVar[str]
    category: ClassVar[NodeCategory]
    Params: ClassVar[type[ParamsBase]] = ParamsBase
    min_inputs: ClassVar[int]
    max_inputs: ClassVar[int | None]
    #: 이 노드가 실행될 수 있는 스펙 timeframe 집합 (ADR 0013). 기본 = 일봉
    #: 전용 — 기존 노드 전부가 일봉 파생 지표라 선언 없이 정확하다. 분봉을
    #: 이해하는 노드만 명시적으로 넓힌다(S4 timeframe-generic 재해석).
    supported_timeframes: ClassVar[frozenset[str]] = frozenset({"D"})
    #: 이 노드가 읽는 **데이터**의 봉 단위 (ADR 0014 S4):
    #:   "execution" = 스펙 timeframe의 봉을 읽는다 (가격-generic — 15m 스펙
    #:                 이면 15분봉으로 판정. 타점 포트 자격의 근거)
    #:   "D"         = 항상 일봉을 읽는다 (시황 게이트·수급·섹터 등 — intraday
    #:                 스펙 안에서도 직전 확정 일봉 기준, cutoff가 보장)
    #:   "none"      = 시세 데이터를 읽지 않는다 (소스·조합·출력류)
    data_timeframe: ClassVar[str] = "D"

    def __init__(self, params: ParamsBase):
        self.params = params


class RegularNode(Node, ABC):
    """일반 노드 — DataFrame in → DataFrame out 통일 시그니처.

    카테고리 베이스가 ``run``을 final처럼 구현하고, 구현체는 카테고리별
    훅(_produce / _filter / _score / _combine / _emit)을 채운다. 모든
    훅은 ``context: ExecutionContext``를 받는다 — 사용 안 하는 노드는 무시.
    """

    @abstractmethod
    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame: ...


class MetaNode(Node, ABC):
    """메타 노드 — 시점 재실행기.

    일반 노드와 달리 자신의 입력 파이프라인 정의를 참조하여 ``ExecutionContext.reference_time``
    을 바꿔가며 반복 실행. Pipeline 엔진이 메타 노드를 만나면 일반 노드의 ``run`` 시그니처
    (DataFrame in → DataFrame out) 대신 sub-pipeline 재실행기를 전달한다. ([ADR 0001])
    """

    category: ClassVar[NodeCategory] = NodeCategory.META
    min_inputs: ClassVar[int] = 1
    max_inputs: ClassVar[int | None] = None

    @abstractmethod
    def run_meta(self, sub_runner, context: ExecutionContext) -> pd.DataFrame:
        """sub_runner.run_at(reference_time)을 호출해 시점 1회 이상 실행 후 결과 DataFrame 반환.

        ``sub_runner``는 duck-typed ``SubPipelineRunner``(``nodes.pipeline``). 메타 노드는
        시점을 자유롭게 제어하므로 입력 DataFrame을 직접 받지 않는다.
        """


class SourceNode(RegularNode, ABC):
    """Source 카테고리 — 입력 없음, ticker 컬럼 포함 DataFrame 출력."""

    category: ClassVar[NodeCategory] = NodeCategory.SOURCE
    min_inputs: ClassVar[int] = 0
    max_inputs: ClassVar[int | None] = 0

    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        if len(inputs) != 0:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Source node expects 0 inputs, got {len(inputs)}",
            )
        out = self._produce(context)
        _require_ticker_column(out, type_name=self.type_name, role="output")
        return out

    @abstractmethod
    def _produce(self, context: ExecutionContext) -> pd.DataFrame: ...


class FilterNode(RegularNode, ABC):
    """Filter 카테고리 — 행만 줄이고 컬럼 집합은 보존."""

    category: ClassVar[NodeCategory] = NodeCategory.FILTER
    min_inputs: ClassVar[int] = 1
    max_inputs: ClassVar[int | None] = 1

    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        if len(inputs) != 1:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Filter node expects 1 input, got {len(inputs)}",
            )
        df_in = inputs[0]
        _require_ticker_column(df_in, type_name=self.type_name, role="input")
        df_out = self._filter(df_in, context)
        _require_ticker_column(df_out, type_name=self.type_name, role="output")
        if len(df_out) > len(df_in):
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    f"Filter node must not increase row count: in={len(df_in)} out={len(df_out)}"
                ),
            )
        in_cols = set(df_in.columns)
        out_cols = set(df_out.columns)
        if in_cols != out_cols:
            added = out_cols - in_cols
            dropped = in_cols - out_cols
            raise NodeContractError(
                type_name=self.type_name,
                message=(
                    f"Filter node must preserve columns: "
                    f"added={sorted(added)} dropped={sorted(dropped)}"
                ),
            )
        return df_out

    @abstractmethod
    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame: ...


class ScoreNode(RegularNode, ABC):
    """Score 카테고리 — 행 수 그대로, 입력 컬럼 보존 + 점수 컬럼 추가."""

    category: ClassVar[NodeCategory] = NodeCategory.SCORE
    min_inputs: ClassVar[int] = 1
    max_inputs: ClassVar[int | None] = 1

    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        if len(inputs) != 1:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Score node expects 1 input, got {len(inputs)}",
            )
        df_in = inputs[0]
        _require_ticker_column(df_in, type_name=self.type_name, role="input")
        df_out = self._score(df_in, context)
        _require_ticker_column(df_out, type_name=self.type_name, role="output")
        if len(df_out) != len(df_in):
            raise NodeContractError(
                type_name=self.type_name,
                message=(f"Score node must preserve row count: in={len(df_in)} out={len(df_out)}"),
            )
        in_cols = set(df_in.columns)
        out_cols = set(df_out.columns)
        missing = in_cols - out_cols
        if missing:
            raise NodeContractError(
                type_name=self.type_name,
                message=(f"Score node must keep input columns; missing={sorted(missing)}"),
            )
        return df_out

    @abstractmethod
    def _score(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame: ...


class CombineNode(RegularNode, ABC):
    """Combine 카테고리 — 두 개 이상 입력을 하나로 합침."""

    category: ClassVar[NodeCategory] = NodeCategory.COMBINE
    min_inputs: ClassVar[int] = 2
    max_inputs: ClassVar[int | None] = None  # 무제한

    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        if len(inputs) < 2:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Combine node expects at least 2 inputs, got {len(inputs)}",
            )
        for i, df in enumerate(inputs):
            _require_ticker_column(df, type_name=self.type_name, role=f"input[{i}]")
        df_out = self._combine(inputs, context)
        _require_ticker_column(df_out, type_name=self.type_name, role="output")
        return df_out

    @abstractmethod
    def _combine(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame: ...


class OutputNode(RegularNode, ABC):
    """Output 카테고리 — 파이프라인 종착점. 외부 효과는 _emit, run은 passthrough."""

    category: ClassVar[NodeCategory] = NodeCategory.OUTPUT
    min_inputs: ClassVar[int] = 1
    max_inputs: ClassVar[int | None] = 1

    def run(self, inputs: list[pd.DataFrame], context: ExecutionContext) -> pd.DataFrame:
        if len(inputs) != 1:
            raise NodeContractError(
                type_name=self.type_name,
                message=f"Output node expects 1 input, got {len(inputs)}",
            )
        df_in = inputs[0]
        _require_ticker_column(df_in, type_name=self.type_name, role="input")
        self._emit(df_in, context)
        return df_in

    @abstractmethod
    def _emit(self, df: pd.DataFrame, context: ExecutionContext) -> None: ...
