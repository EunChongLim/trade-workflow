from abc import ABC, abstractmethod
from enum import Enum
from typing import ClassVar

import pandas as pd
from pydantic import BaseModel, ConfigDict

TICKER_COLUMN = "ticker"


class NodeCategory(str, Enum):
    SOURCE = "source"
    FILTER = "filter"
    SCORE = "score"
    COMBINE = "combine"
    OUTPUT = "output"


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

    def __init__(self, params: ParamsBase):
        self.params = params


class RegularNode(Node, ABC):
    """일반 노드 — DataFrame in → DataFrame out 통일 시그니처.

    카테고리 베이스가 ``run``을 final처럼 구현하고, 구현체는 카테고리별
    훅(_produce / _filter / _score / _combine / _emit)을 채운다.
    """

    @abstractmethod
    def run(self, inputs: list[pd.DataFrame]) -> pd.DataFrame: ...


class MetaNode(Node, ABC):
    """메타 노드 — 시점 재실행기. Phase 2에서 구체화. 현 시점은 marker."""
