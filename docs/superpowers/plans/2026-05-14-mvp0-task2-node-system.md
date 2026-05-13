# MVP 0 / 작업 단위 2 — 노드 시스템 핵심 추상화 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** swing-trader 백엔드에 `Node` 베이스 클래스, `Pipeline` 실행 엔진, `@register_node` 레지스트리, 그래프 직렬화 모델을 추가한다. 본 작업 단위는 추상화만 도입하며, 실제 노드 구현체는 작업 단위 4가 담당한다.

**Architecture:** `backend/src/swing_trader/nodes/` 패키지 신설. 의존성 방향 `errors.py → base.py → registry.py → pipeline.py → __init__.py`. 더미 노드(`tests/nodes/_dummies.py`)로 TDD 진행.

**Tech Stack:** Python 3.12, pydantic v2, pandas, pytest

**Spec:** [2026-05-14-mvp0-task2-node-system-design.md](../specs/2026-05-14-mvp0-task2-node-system-design.md)

---

## 사전 준비 (시작 전 확인)

- 작업 디렉토리: `C:\Users\ecLim\Desktop\ToyProject\swing-trader`
- 작업 단위 1이 완료되어 백엔드 환경 동작:
  - `cd backend && uv run pytest` → 1 passed (test_health_returns_ok)
- 현재 브랜치: master, working tree clean
- 모든 명령은 Bash 도구 또는 PowerShell에서 실행 가능. plan의 명령은 Bash 기준(`cd backend && ...`). PowerShell 사용 시 `&&`을 `;`로 바꾸거나 별도 호출.

준비 안 되어 있으면 진행 멈추고 사용자에게 알릴 것.

---

## 파일 구조 매핑 (전체 작업 단위에서 만들 파일)

**소스 (5개):**
- `backend/src/swing_trader/nodes/__init__.py` — 공개 API 재노출
- `backend/src/swing_trader/nodes/errors.py` — `PipelineValidationError`, `NodeExecutionError`
- `backend/src/swing_trader/nodes/base.py` — `Node`, `ParamsBase`, `NodeCategory`
- `backend/src/swing_trader/nodes/registry.py` — `_REGISTRY`, `register_node`, `get_node_class`, `list_nodes`, `clear_registry`
- `backend/src/swing_trader/nodes/pipeline.py` — `NodeSpec`, `EdgeSpec`, `PipelineSpec`, `PipelineResult`, `Pipeline`

**테스트 (7개):**
- `backend/tests/nodes/__init__.py`
- `backend/tests/nodes/_dummies.py` — 더미 노드 (테스트 헬퍼)
- `backend/tests/nodes/conftest.py` — `clear_registry` 자동 fixture
- `backend/tests/nodes/test_errors.py`
- `backend/tests/nodes/test_base.py`
- `backend/tests/nodes/test_registry.py`
- `backend/tests/nodes/test_pipeline.py`

**기타:**
- `docs/implementation-plan.md` — 작업 단위 2 완료 표시 (마지막 Task)

---

## Task 1 — 패키지 구조 + errors.py

**Files:**
- Create: `backend/src/swing_trader/nodes/__init__.py` (빈)
- Create: `backend/src/swing_trader/nodes/errors.py`
- Create: `backend/tests/nodes/__init__.py` (빈)
- Create: `backend/tests/nodes/test_errors.py`

- [ ] **Step 1: 디렉토리 + 빈 `__init__.py` 2개 생성**

```bash
mkdir -p backend/src/swing_trader/nodes backend/tests/nodes
```

빈 파일 2개:
- `backend/src/swing_trader/nodes/__init__.py` (빈)
- `backend/tests/nodes/__init__.py` (빈)

- [ ] **Step 2: 실패하는 테스트 작성**

파일: `backend/tests/nodes/test_errors.py`

```python
import pytest

from swing_trader.nodes.errors import NodeExecutionError, PipelineValidationError


def test_pipeline_validation_error_is_exception():
    with pytest.raises(PipelineValidationError, match="bad graph"):
        raise PipelineValidationError("bad graph")


def test_node_execution_error_carries_context():
    cause = RuntimeError("boom")
    err = NodeExecutionError(node_id="n1", node_type="dummy", cause=cause)
    assert err.node_id == "n1"
    assert err.node_type == "dummy"
    assert err.cause is cause
    assert "n1" in str(err)
    assert "dummy" in str(err)
    assert "boom" in str(err)


def test_node_execution_error_is_exception():
    with pytest.raises(NodeExecutionError):
        raise NodeExecutionError(node_id="n2", node_type="x", cause=ValueError("v"))
```

- [ ] **Step 3: 테스트 실행 → 실패 확인**

```bash
cd backend && uv run pytest tests/nodes/test_errors.py -v
```

Expected: `ModuleNotFoundError: No module named 'swing_trader.nodes.errors'` (collect 단계 실패).

- [ ] **Step 4: 최소 구현 작성**

파일: `backend/src/swing_trader/nodes/errors.py`

```python
class PipelineValidationError(Exception):
    """그래프 검증 단계에서 발생하는 에러. API는 400으로 매핑."""


class NodeExecutionError(Exception):
    """노드 run() 실행 중 발생한 에러. API는 500으로 매핑."""

    def __init__(self, node_id: str, node_type: str, cause: Exception):
        self.node_id = node_id
        self.node_type = node_type
        self.cause = cause
        super().__init__(f"Node {node_id} ({node_type}) failed: {cause}")
```

- [ ] **Step 5: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_errors.py -v
```

Expected: 3 passed.

- [ ] **Step 6: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/__init__.py \
        backend/src/swing_trader/nodes/errors.py \
        backend/tests/nodes/__init__.py \
        backend/tests/nodes/test_errors.py
git commit -m "feat(nodes): add error types for pipeline validation and node execution"
```

---

## Task 2 — base.py (Node, ParamsBase, NodeCategory)

**Files:**
- Create: `backend/src/swing_trader/nodes/base.py`
- Create: `backend/tests/nodes/test_base.py`

- [ ] **Step 1: 실패하는 테스트 작성**

파일: `backend/tests/nodes/test_base.py`

```python
import pandas as pd
import pytest
from pydantic import ValidationError

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase


def test_node_category_values():
    assert NodeCategory.SOURCE.value == "source"
    assert NodeCategory.FILTER.value == "filter"
    assert NodeCategory.SCORE.value == "score"
    assert NodeCategory.COMBINE.value == "combine"
    assert NodeCategory.OUTPUT.value == "output"


def test_params_base_rejects_unknown_keys():
    class MyParams(ParamsBase):
        foo: int = 5

    MyParams(foo=10)  # ok
    with pytest.raises(ValidationError):
        MyParams(foo=10, bar=1)  # extra key rejected


def test_node_is_abstract():
    # 추상 메서드 run을 구현하지 않으면 인스턴스화 불가
    class IncompleteNode(Node):
        type_name = "incomplete"
        category = NodeCategory.FILTER
        display_name = "Incomplete"

    with pytest.raises(TypeError):
        IncompleteNode(ParamsBase())


def test_node_subclass_can_be_instantiated_and_run():
    class TrivialNode(Node):
        type_name = "trivial"
        category = NodeCategory.FILTER
        display_name = "Trivial"
        Params = ParamsBase

        def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
            return df if df is not None else pd.DataFrame()

    node = TrivialNode(ParamsBase())
    out = node.run(pd.DataFrame({"ticker": ["005930"]}))
    assert list(out["ticker"]) == ["005930"]

    out_none = node.run(None)
    assert out_none.empty
```

- [ ] **Step 2: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_base.py -v
```

Expected: `ModuleNotFoundError: No module named 'swing_trader.nodes.base'`.

- [ ] **Step 3: 최소 구현 작성**

파일: `backend/src/swing_trader/nodes/base.py`

```python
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
```

- [ ] **Step 4: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_base.py -v
```

Expected: 4 passed.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/base.py backend/tests/nodes/test_base.py
git commit -m "feat(nodes): add Node ABC, ParamsBase, and NodeCategory enum"
```

---

## Task 3 — registry.py + 더미 노드 + 격리 fixture

**Files:**
- Create: `backend/src/swing_trader/nodes/registry.py`
- Create: `backend/tests/nodes/_dummies.py`
- Create: `backend/tests/nodes/conftest.py`
- Create: `backend/tests/nodes/test_registry.py`

- [ ] **Step 1: 더미 노드 정의 (등록 데코레이터 없이 클래스 정의만)**

파일: `backend/tests/nodes/_dummies.py`

```python
"""테스트 전용 더미 노드 모음. 실제 노드 구현체는 작업 단위 4에서 추가."""

from __future__ import annotations

import pandas as pd
from pydantic import Field

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase


class DummySource(Node):
    type_name = "dummy_source"
    category = NodeCategory.SOURCE
    display_name = "Dummy Source"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {"ticker": "005930", "name": "삼성전자"},
                {"ticker": "000660", "name": "SK하이닉스"},
                {"ticker": "035420", "name": "NAVER"},
            ]
        )


class DummyAddColumnParams(ParamsBase):
    column: str = "score_dummy"
    value: float = 1.0


class DummyAddColumn(Node):
    type_name = "dummy_add_column"
    category = NodeCategory.SCORE
    display_name = "Dummy Add Column"
    Params = DummyAddColumnParams

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        out = df.copy()
        out[self.params.column] = self.params.value
        return out


class DummyDropRowsParams(ParamsBase):
    keep_top_n: int = Field(default=2, ge=0)


class DummyDropRows(Node):
    type_name = "dummy_drop_rows"
    category = NodeCategory.FILTER
    display_name = "Dummy Drop Rows"
    Params = DummyDropRowsParams

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        return df.head(self.params.keep_top_n).copy()


class DummyOutput(Node):
    type_name = "dummy_output"
    category = NodeCategory.OUTPUT
    display_name = "Dummy Output"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        return df.copy()


class DummyFailing(Node):
    type_name = "dummy_failing"
    category = NodeCategory.FILTER
    display_name = "Dummy Failing"
    Params = ParamsBase

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        raise RuntimeError("boom")


ALL_DUMMIES: list[type[Node]] = [
    DummySource,
    DummyAddColumn,
    DummyDropRows,
    DummyOutput,
    DummyFailing,
]
```

- [ ] **Step 2: 테스트 격리 fixture 작성**

파일: `backend/tests/nodes/conftest.py`

```python
"""테스트 격리: 매 테스트마다 글로벌 레지스트리를 비움."""

import pytest

from swing_trader.nodes.registry import clear_registry


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()
```

- [ ] **Step 3: 실패하는 레지스트리 테스트 작성**

파일: `backend/tests/nodes/test_registry.py`

```python
import pytest

from swing_trader.nodes.base import Node, NodeCategory, ParamsBase
from swing_trader.nodes.registry import (
    clear_registry,
    get_node_class,
    list_nodes,
    register_node,
)

from ._dummies import DummyAddColumn, DummyOutput, DummySource


def test_register_and_get():
    register_node(DummySource)
    assert get_node_class("dummy_source") is DummySource


def test_get_unknown_raises():
    with pytest.raises(KeyError, match="dummy_source"):
        get_node_class("dummy_source")


def test_duplicate_registration_rejected():
    register_node(DummySource)
    with pytest.raises(ValueError, match="Duplicate"):
        register_node(DummySource)


def test_empty_type_name_rejected():
    class NoTypeName(Node):
        type_name = ""
        category = NodeCategory.FILTER
        display_name = "Bad"
        Params = ParamsBase

        def run(self, df):
            return df

    with pytest.raises(ValueError, match="type_name"):
        register_node(NoTypeName)


def test_list_nodes_returns_metadata_and_schema():
    register_node(DummySource)
    register_node(DummyAddColumn)
    items = list_nodes()
    types = {item["type"] for item in items}
    assert types == {"dummy_source", "dummy_add_column"}
    for item in items:
        assert "category" in item
        assert "display_name" in item
        assert "params_schema" in item
        # Pydantic v2 model_json_schema 는 dict 반환
        assert isinstance(item["params_schema"], dict)


def test_clear_registry_empties_state():
    register_node(DummyOutput)
    clear_registry()
    assert list_nodes() == []
```

- [ ] **Step 4: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_registry.py -v
```

Expected: `ModuleNotFoundError: No module named 'swing_trader.nodes.registry'`.

- [ ] **Step 5: 구현 작성**

파일: `backend/src/swing_trader/nodes/registry.py`

```python
from __future__ import annotations

from .base import Node

_REGISTRY: dict[str, type[Node]] = {}


def register_node(cls: type[Node]) -> type[Node]:
    """클래스 데코레이터. 모듈 import 시점에 글로벌 레지스트리에 등록."""
    type_name = getattr(cls, "type_name", None)
    if not type_name:
        raise ValueError(f"{cls.__name__}.type_name must be a non-empty string")
    if type_name in _REGISTRY:
        raise ValueError(
            f"Duplicate node type_name: {type_name} "
            f"(already registered as {_REGISTRY[type_name].__name__})"
        )
    _REGISTRY[type_name] = cls
    return cls


def get_node_class(type_name: str) -> type[Node]:
    if type_name not in _REGISTRY:
        raise KeyError(f"Unknown node type: {type_name}")
    return _REGISTRY[type_name]


def list_nodes() -> list[dict]:
    """라이브러리 메타 정보 + 각 노드의 파라미터 JSON Schema."""
    return [
        {
            "type": cls.type_name,
            "category": cls.category.value,
            "display_name": cls.display_name,
            "params_schema": cls.Params.model_json_schema(),
        }
        for cls in _REGISTRY.values()
    ]


def clear_registry() -> None:
    """테스트 전용. 프로덕션 코드에서 호출하지 말 것."""
    _REGISTRY.clear()
```

- [ ] **Step 6: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_registry.py -v
```

Expected: 6 passed.

- [ ] **Step 7: 전체 nodes 테스트 회귀 확인**

```bash
cd backend && uv run pytest tests/nodes/ -v
```

Expected: errors(3) + base(4) + registry(6) = 13 passed.

- [ ] **Step 8: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/registry.py \
        backend/tests/nodes/_dummies.py \
        backend/tests/nodes/conftest.py \
        backend/tests/nodes/test_registry.py
git commit -m "feat(nodes): add registry with @register_node decorator and dummy nodes for tests"
```

---

## Task 4 — pipeline.py 직렬화 모델 (NodeSpec/EdgeSpec/PipelineSpec/PipelineResult)

Pipeline 클래스 구현 전, 직렬화 모델만 먼저 검증한다. 다음 Task에서 검증·실행 로직 추가.

**Files:**
- Create: `backend/src/swing_trader/nodes/pipeline.py` (직렬화 모델 + Pipeline 빈 클래스)
- Create: `backend/tests/nodes/test_pipeline.py` (직렬화 부분만)

- [ ] **Step 1: 실패하는 테스트 작성**

파일: `backend/tests/nodes/test_pipeline.py`

```python
import pytest

from swing_trader.nodes.pipeline import (
    EdgeSpec,
    NodeSpec,
    PipelineResult,
    PipelineSpec,
)


def test_node_spec_parse_minimal():
    node = NodeSpec(id="n1", type="dummy_source")
    assert node.id == "n1"
    assert node.type == "dummy_source"
    assert node.params == {}


def test_node_spec_parse_with_params():
    node = NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1})
    assert node.params == {"keep_top_n": 1}


def test_node_spec_rejects_empty_id():
    with pytest.raises(Exception):
        NodeSpec(id="", type="x")


def test_edge_spec_parse():
    edge = EdgeSpec(source="a", target="b")
    assert edge.source == "a"
    assert edge.target == "b"


def test_pipeline_spec_from_dict():
    data = {
        "nodes": [
            {"id": "n1", "type": "dummy_source", "params": {}},
            {"id": "n2", "type": "dummy_output", "params": {}},
        ],
        "edges": [{"source": "n1", "target": "n2"}],
    }
    spec = PipelineSpec(**data)
    assert len(spec.nodes) == 2
    assert len(spec.edges) == 1
    assert spec.edges[0].source == "n1"


def test_pipeline_spec_empty_is_allowed():
    spec = PipelineSpec(nodes=[], edges=[])
    assert spec.nodes == []
    assert spec.edges == []


def test_pipeline_result_shape():
    result = PipelineResult(
        node_results={"n1": [{"ticker": "005930"}]},
        terminal_node_ids=["n1"],
    )
    assert result.node_results["n1"] == [{"ticker": "005930"}]
    assert result.terminal_node_ids == ["n1"]
```

- [ ] **Step 2: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: `ModuleNotFoundError: No module named 'swing_trader.nodes.pipeline'`.

- [ ] **Step 3: 직렬화 모델 + 빈 Pipeline 클래스 작성**

파일: `backend/src/swing_trader/nodes/pipeline.py`

```python
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class NodeSpec(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class EdgeSpec(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class PipelineSpec(BaseModel):
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]


class PipelineResult(BaseModel):
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]


class Pipeline:
    """다음 Task에서 검증·실행 로직 추가."""

    def __init__(self, spec: PipelineSpec):
        self.spec = spec
```

- [ ] **Step 4: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: 7 passed.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/pipeline.py backend/tests/nodes/test_pipeline.py
git commit -m "feat(nodes): add pipeline serialization models (NodeSpec, EdgeSpec, PipelineSpec, PipelineResult)"
```

---

## Task 5 — Pipeline 검증 (`_validate` + 위상 정렬)

검증 단계가 모든 정적 오류를 잡는다. 실행 로직은 Task 6에서.

**Files:**
- Modify: `backend/src/swing_trader/nodes/pipeline.py` (검증 로직 추가)
- Modify: `backend/tests/nodes/test_pipeline.py` (검증 테스트 추가)

- [ ] **Step 1: 실패하는 검증 테스트 추가**

`backend/tests/nodes/test_pipeline.py` 에 다음 내용 추가. 새로운 `import` 줄은 파일 상단 import 블록에 합치고, 함수 정의는 파일 끝에 붙인다.

```python
import pytest

from swing_trader.nodes.errors import PipelineValidationError
from swing_trader.nodes.pipeline import Pipeline
from swing_trader.nodes.registry import register_node

from ._dummies import (
    DummyAddColumn,
    DummyDropRows,
    DummyFailing,
    DummyOutput,
    DummySource,
)


def _register_basic_dummies():
    register_node(DummySource)
    register_node(DummyAddColumn)
    register_node(DummyDropRows)
    register_node(DummyOutput)
    register_node(DummyFailing)


def test_validation_duplicate_node_id():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n1", type="dummy_output"),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Duplicate"):
        Pipeline(spec)


def test_validation_edge_source_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="ghost", target="n1")],
    )
    with pytest.raises(PipelineValidationError, match="source not found"):
        Pipeline(spec)


def test_validation_edge_target_not_found():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="dummy_source")],
        edges=[EdgeSpec(source="n1", target="ghost")],
    )
    with pytest.raises(PipelineValidationError, match="target not found"):
        Pipeline(spec)


def test_validation_unknown_node_type():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[NodeSpec(id="n1", type="nonexistent")],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Unknown node type"):
        Pipeline(spec)


def test_validation_invalid_params():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_drop_rows", params={"keep_top_n": -5}),
        ],
        edges=[],
    )
    with pytest.raises(PipelineValidationError, match="Invalid params"):
        Pipeline(spec)


def test_validation_multiple_inputs_rejected():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_source"),
            NodeSpec(id="b", type="dummy_source"),
            NodeSpec(id="c", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="a", target="c"),
            EdgeSpec(source="b", target="c"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="single input"):
        Pipeline(spec)


def test_validation_cycle_detected():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="a", type="dummy_add_column"),
            NodeSpec(id="b", type="dummy_add_column"),
        ],
        edges=[
            EdgeSpec(source="a", target="b"),
            EdgeSpec(source="b", target="a"),
        ],
    )
    with pytest.raises(PipelineValidationError, match="Cycle"):
        Pipeline(spec)


def test_validation_valid_linear_pipeline_succeeds():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column"),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    # 예외 발생 안 함
    Pipeline(spec)
```

- [ ] **Step 2: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: 새 테스트들이 모두 실패. 사유: `Pipeline.__init__`이 검증을 안 함.

- [ ] **Step 3: 검증 로직 구현**

`backend/src/swing_trader/nodes/pipeline.py` 전체를 다음으로 교체:

```python
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from pydantic import BaseModel, Field

from .errors import PipelineValidationError
from .registry import get_node_class


class NodeSpec(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class EdgeSpec(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class PipelineSpec(BaseModel):
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]


class PipelineResult(BaseModel):
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]


class Pipeline:
    def __init__(self, spec: PipelineSpec):
        self.spec = spec
        self._adjacency: dict[str, list[str]] = defaultdict(list)
        self._reverse_adjacency: dict[str, list[str]] = defaultdict(list)
        self._instances: dict = {}  # node_id -> Node instance
        self._topological_order: list[str] = []
        self._validate()

    def _validate(self) -> None:
        node_ids_list = [n.id for n in self.spec.nodes]
        node_ids = set(node_ids_list)

        if len(node_ids) != len(node_ids_list):
            raise PipelineValidationError("Duplicate node id")

        for edge in self.spec.edges:
            if edge.source not in node_ids:
                raise PipelineValidationError(f"Edge source not found: {edge.source}")
            if edge.target not in node_ids:
                raise PipelineValidationError(f"Edge target not found: {edge.target}")

        for edge in self.spec.edges:
            self._adjacency[edge.source].append(edge.target)
            self._reverse_adjacency[edge.target].append(edge.source)

        for target_id, sources in self._reverse_adjacency.items():
            if len(sources) > 1:
                raise PipelineValidationError(
                    f"Node {target_id} has {len(sources)} inputs; "
                    f"MVP 0 supports single input only"
                )

        for node_spec in self.spec.nodes:
            try:
                cls = get_node_class(node_spec.type)
            except KeyError as e:
                raise PipelineValidationError(f"Unknown node type: {node_spec.type}") from e
            try:
                params = cls.Params(**node_spec.params)
            except Exception as e:
                raise PipelineValidationError(
                    f"Invalid params for node {node_spec.id} ({node_spec.type}): {e}"
                ) from e
            self._instances[node_spec.id] = cls(params)

        self._topological_order = self._topological_sort(node_ids)

    def _topological_sort(self, node_ids: set[str]) -> list[str]:
        in_degree = {nid: len(self._reverse_adjacency[nid]) for nid in node_ids}
        queue = deque(sorted([nid for nid, deg in in_degree.items() if deg == 0]))
        order: list[str] = []
        while queue:
            nid = queue.popleft()
            order.append(nid)
            for next_id in sorted(self._adjacency[nid]):
                in_degree[next_id] -= 1
                if in_degree[next_id] == 0:
                    queue.append(next_id)
        if len(order) != len(node_ids):
            raise PipelineValidationError("Cycle detected in pipeline graph")
        return order
```

(위상 정렬에서 `sorted(...)`를 사용해 출력 순서를 결정적으로 만든다 — 테스트 안정성 향상.)

- [ ] **Step 4: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: Task 4의 7개 + Task 5의 8개 = 15 passed.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/pipeline.py backend/tests/nodes/test_pipeline.py
git commit -m "feat(nodes): add Pipeline validation (graph integrity, params, topological sort)"
```

---

## Task 6 — Pipeline 실행 (`run`)

**Files:**
- Modify: `backend/src/swing_trader/nodes/pipeline.py` (`run` 메서드 추가)
- Modify: `backend/tests/nodes/test_pipeline.py` (실행 테스트 추가)

- [ ] **Step 1: 실패하는 실행 테스트 추가**

`backend/tests/nodes/test_pipeline.py` 에 다음 내용 추가. 새로운 `import` 줄은 파일 상단 import 블록에 합치고, 함수 정의는 파일 끝에 붙인다.

```python
from swing_trader.nodes.errors import NodeExecutionError


def test_run_linear_pipeline_propagates_dataframe():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_add_column", params={"column": "tagged", "value": 7}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()

    assert set(result.node_results.keys()) == {"n1", "n2", "n3"}
    assert result.terminal_node_ids == ["n3"]

    n1_rows = result.node_results["n1"]
    assert len(n1_rows) == 3
    assert "tagged" not in n1_rows[0]

    n2_rows = result.node_results["n2"]
    assert all(row["tagged"] == 7 for row in n2_rows)

    n3_rows = result.node_results["n3"]
    assert all(row["tagged"] == 7 for row in n3_rows)


def test_run_branch_pipeline_has_two_terminals():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="src", type="dummy_source"),
            NodeSpec(id="left", type="dummy_output"),
            NodeSpec(id="mid", type="dummy_add_column"),
            NodeSpec(id="right", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="src", target="left"),
            EdgeSpec(source="src", target="mid"),
            EdgeSpec(source="mid", target="right"),
        ],
    )
    result = Pipeline(spec).run()
    assert set(result.terminal_node_ids) == {"left", "right"}
    # 좌측 분기는 컬럼 추가 안 됨
    assert "score_dummy" not in result.node_results["left"][0]
    # 우측 분기는 컬럼 추가됨
    assert "score_dummy" in result.node_results["right"][0]


def test_run_propagates_node_execution_error():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_failing"),
        ],
        edges=[EdgeSpec(source="n1", target="n2")],
    )
    with pytest.raises(NodeExecutionError) as exc_info:
        Pipeline(spec).run()

    err = exc_info.value
    assert err.node_id == "n2"
    assert err.node_type == "dummy_failing"
    assert isinstance(err.cause, RuntimeError)
    assert "boom" in str(err.cause)


def test_run_filter_drops_rows():
    _register_basic_dummies()
    spec = PipelineSpec(
        nodes=[
            NodeSpec(id="n1", type="dummy_source"),
            NodeSpec(id="n2", type="dummy_drop_rows", params={"keep_top_n": 1}),
            NodeSpec(id="n3", type="dummy_output"),
        ],
        edges=[
            EdgeSpec(source="n1", target="n2"),
            EdgeSpec(source="n2", target="n3"),
        ],
    )
    result = Pipeline(spec).run()
    assert len(result.node_results["n1"]) == 3
    assert len(result.node_results["n2"]) == 1
    assert len(result.node_results["n3"]) == 1
```

- [ ] **Step 2: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: 새 실행 테스트 4개 실패 (`Pipeline` 객체에 `run` 메서드 없음).

- [ ] **Step 3: `run` 메서드 + 필요한 import 추가**

`backend/src/swing_trader/nodes/pipeline.py` 의 import 부분 수정 + `Pipeline` 클래스에 `run` 메서드 추가.

import 부분 (파일 상단):

```python
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from .errors import NodeExecutionError, PipelineValidationError
from .registry import get_node_class
```

`Pipeline` 클래스 끝(`_topological_sort` 메서드 다음)에 추가:

```python
    def run(self) -> PipelineResult:
        results: dict[str, pd.DataFrame] = {}

        for nid in self._topological_order:
            node = self._instances[nid]
            incoming = self._reverse_adjacency[nid]
            if len(incoming) == 0:
                df_in: pd.DataFrame | None = None
            else:
                df_in = results[incoming[0]]

            try:
                df_out = node.run(df_in)
            except Exception as e:
                raise NodeExecutionError(
                    node_id=nid,
                    node_type=node.type_name,
                    cause=e,
                ) from e

            results[nid] = df_out

        terminal_ids = [nid for nid in self._topological_order if not self._adjacency[nid]]
        return PipelineResult(
            node_results={
                nid: df.to_dict(orient="records") for nid, df in results.items()
            },
            terminal_node_ids=terminal_ids,
        )
```

- [ ] **Step 4: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_pipeline.py -v
```

Expected: 7(직렬화) + 8(검증) + 4(실행) = 19 passed.

- [ ] **Step 5: 전체 nodes 테스트 회귀 확인**

```bash
cd backend && uv run pytest tests/nodes/ -v
```

Expected: errors(3) + base(4) + registry(6) + pipeline(19) = 32 passed.

- [ ] **Step 6: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/pipeline.py backend/tests/nodes/test_pipeline.py
git commit -m "feat(nodes): add Pipeline.run with fail-fast execution and result aggregation"
```

---

## Task 7 — 공개 API 재노출 (`nodes/__init__.py`)

다른 모듈(작업 단위 4, 5)이 `from swing_trader.nodes import Node, register_node, ...` 한 줄로 쓸 수 있게.

**Files:**
- Modify: `backend/src/swing_trader/nodes/__init__.py`
- Create: `backend/tests/nodes/test_public_api.py`

- [ ] **Step 1: 공개 API 테스트 작성**

파일: `backend/tests/nodes/test_public_api.py`

```python
"""nodes 패키지의 공개 API가 한 import 경로로 노출되는지 검증."""


def test_public_api_imports():
    from swing_trader.nodes import (
        EdgeSpec,
        Node,
        NodeCategory,
        NodeExecutionError,
        NodeSpec,
        ParamsBase,
        Pipeline,
        PipelineResult,
        PipelineSpec,
        PipelineValidationError,
        clear_registry,
        get_node_class,
        list_nodes,
        register_node,
    )

    # 단순 reachability 확인
    assert Node is not None
    assert Pipeline is not None
    assert callable(register_node)
    assert callable(get_node_class)
    assert callable(list_nodes)
    assert callable(clear_registry)
    assert NodeCategory.FILTER.value == "filter"
    assert issubclass(PipelineValidationError, Exception)
    assert issubclass(NodeExecutionError, Exception)
    assert hasattr(ParamsBase, "model_config")
    assert hasattr(NodeSpec, "model_fields")
    assert hasattr(EdgeSpec, "model_fields")
    assert hasattr(PipelineSpec, "model_fields")
    assert hasattr(PipelineResult, "model_fields")
```

- [ ] **Step 2: 테스트 실행 → 실패**

```bash
cd backend && uv run pytest tests/nodes/test_public_api.py -v
```

Expected: `ImportError` — `__init__.py`가 빈 파일이라 심볼 없음.

- [ ] **Step 3: `__init__.py` 작성**

파일: `backend/src/swing_trader/nodes/__init__.py`

```python
"""swing-trader 노드 시스템 — 베이스, 레지스트리, 파이프라인."""

from .base import Node, NodeCategory, ParamsBase
from .errors import NodeExecutionError, PipelineValidationError
from .pipeline import (
    EdgeSpec,
    NodeSpec,
    Pipeline,
    PipelineResult,
    PipelineSpec,
)
from .registry import clear_registry, get_node_class, list_nodes, register_node

__all__ = [
    "Node",
    "NodeCategory",
    "ParamsBase",
    "NodeExecutionError",
    "PipelineValidationError",
    "EdgeSpec",
    "NodeSpec",
    "Pipeline",
    "PipelineResult",
    "PipelineSpec",
    "clear_registry",
    "get_node_class",
    "list_nodes",
    "register_node",
]
```

- [ ] **Step 4: 테스트 재실행 → 통과**

```bash
cd backend && uv run pytest tests/nodes/test_public_api.py -v
```

Expected: 1 passed.

- [ ] **Step 5: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add backend/src/swing_trader/nodes/__init__.py backend/tests/nodes/test_public_api.py
git commit -m "feat(nodes): re-export public API from swing_trader.nodes"
```

---

## Task 8 — 전체 회귀 + ruff + implementation-plan 업데이트

**Files:**
- Modify: `docs/implementation-plan.md`

- [ ] **Step 1: 전체 백엔드 테스트 실행 — 회귀 확인**

```bash
cd backend && uv run pytest -v
```

Expected:
- `tests/test_health.py::test_health_returns_ok` (작업 단위 1) — passed
- `tests/nodes/test_errors.py` — 3 passed
- `tests/nodes/test_base.py` — 4 passed
- `tests/nodes/test_registry.py` — 6 passed
- `tests/nodes/test_pipeline.py` — 19 passed
- `tests/nodes/test_public_api.py` — 1 passed

합계 **34 passed**.

- [ ] **Step 2: ruff 검사 (lint + format)**

```bash
cd backend && uv run ruff check . && uv run ruff format --check .
```

Expected: 모든 검사 통과. 위반 시 다음으로 수정:

```bash
cd backend && uv run ruff check --fix . && uv run ruff format .
```

수정 후 변경 사항을 stage하고 마지막 commit에 포함(또는 별도 commit).

- [ ] **Step 3: implementation-plan.md 업데이트**

`docs/implementation-plan.md`의 "현재 진행 상태" 섹션에서 다음을 찾기:

```markdown
- [x] MVP 0 / 작업 단위 1 (프로젝트 골격 설정)
- [ ] **다음 작업: MVP 0 / 작업 단위 2 (노드 시스템 핵심 추상화)**
```

다음으로 교체:

```markdown
- [x] MVP 0 / 작업 단위 1 (프로젝트 골격 설정)
- [x] MVP 0 / 작업 단위 2 (노드 시스템 핵심 추상화)
- [ ] **다음 작업: MVP 0 / 작업 단위 3 (데이터 소스 추상화 + pykrx 구현체)**
```

- [ ] **Step 4: commit**

```bash
cd /c/Users/ecLim/Desktop/ToyProject/swing-trader
git add docs/implementation-plan.md
# ruff 자동 수정이 있었다면 그것도 함께 stage:
git add -A backend/src/swing_trader/nodes/ backend/tests/nodes/ 2>/dev/null || true
git commit -m "docs: mark MVP 0 task 2 (node system) complete"
```

- [ ] **Step 5: 최종 git log 확인**

```bash
git log --oneline | head -15
```

Expected: 작업 단위 2의 commit 8개 (Task 1~7 각 1개 + Task 8 마무리) + 작업 단위 1의 7개 + spec commit 1개 = 약 16개 commit.

---

## 완료 기준 재확인

본 plan을 끝까지 실행하면 다음이 모두 성립:

1. `cd backend && uv run pytest` — 34 passed (작업 단위 1의 1개 + 본 작업 단위의 33개)
2. `cd backend && uv run ruff check . && uv run ruff format --check .` — 모두 통과
3. `from swing_trader.nodes import Node, Pipeline, register_node, ...` 한 줄 import 가능
4. 더미 노드 5개를 사용한 단위/통합 테스트로 검증된 추상화
5. `docs/implementation-plan.md`의 "현재 진행 상태"가 작업 단위 3을 다음 작업으로 가리킴

---

## 위험 및 회피

- **글로벌 레지스트리의 테스트 간 누수**: `conftest.py`의 `autouse fixture`가 매 테스트마다 `clear_registry()` 호출하여 격리. 작업 단위 4에서 실제 라이브러리 모듈을 만들면 import 시점에 자동 등록되므로, 그땐 fixture를 조정해야 함(본 작업 단위 범위 밖).
- **`tests/nodes/_dummies.py`의 `from ._dummies` 상대 import**: `tests/nodes/__init__.py`가 존재해야 동작. Task 1에서 만들었음 — 빠지지 않게 확인.
- **위상 정렬의 비결정성**: `sorted(...)`로 ID 정렬을 통해 결정적으로 만들었음. 분기 테스트에서 `set()` 비교로 추가 안전망.
- **`pd.DataFrame.to_dict(orient="records")` + NaN**: 더미 노드에서는 NaN 발생하지 않음. 실제 노드 구현 시 NaN/Decimal 등은 노드가 정리하는 책임(spec에 명시).
- **Pydantic v2의 `extra="forbid"` 에러 메시지 변경 가능성**: 본 plan의 테스트는 `pytest.raises(ValidationError)` 만 검증하고 메시지 본문은 검증 안 함 — 안정.
- **Pipeline 검증에서 빈 nodes 리스트**: 위상 정렬 결과 빈 리스트, run() 결과는 빈 dict + 빈 terminal. 명시적 테스트는 없지만 자연 동작 — 필요 시 추가.
