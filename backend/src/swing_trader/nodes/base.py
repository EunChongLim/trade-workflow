from abc import ABC, abstractmethod
from enum import Enum

import pandas as pd
from pydantic import BaseModel, ConfigDict


class NodeCategory(str, Enum):
    SOURCE = "source"
    FILTER = "filter"
    SCORE = "score"
    COMBINE = "combine"
    OUTPUT = "output"


class ParamsBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Node(ABC):
    type_name: str
    category: NodeCategory
    display_name: str
    Params: type[ParamsBase] = ParamsBase

    def __init__(self, params: ParamsBase):
        self.params = params

    @abstractmethod
    def run(self, df: pd.DataFrame | None) -> pd.DataFrame: ...
