# MVP 0 / 작업 단위 2 — 노드 시스템 핵심 추상화

- **날짜**: 2026-05-14
- **상태**: Approved
- **연관 문서**: [implementation-plan.md](../../implementation-plan.md) — MVP 0 § 작업 단위 2, [CONTEXT.md](../../../CONTEXT.md) — 도메인 모델, [ADR 0001](../../adr/0001-backtest-as-meta-node.md), [ADR 0002](../../adr/0002-dataframe-node-data-model.md), [node-catalog.md](../../node-catalog.md)

## 목표

swing-trader 백엔드의 노드 시스템 핵심 추상화 4가지를 만든다:

1. `Node` 베이스 클래스 — 노드가 따라야 할 시그니처/메타정보 계약
2. `Pipeline` — 노드 그래프를 받아 위상 정렬 후 순차 실행
3. 노드 등록 메커니즘 — `@register_node` 데코레이터로 라이브러리 구축
4. 직렬화 형식 — 프론트와 주고받을 JSON 구조

본 작업 단위는 **추상화만** 만든다. 실제 노드 3개(`KOSPI200SourceNode`, `BoxBreakoutFilterNode`, `ResultListOutputNode`)와 데이터 소스는 후속 작업 단위 3·4에서 추가한다. 검증은 더미 노드를 사용한 단위 테스트로 한다.

## 확정된 기술 결정

| 영역 | 선택 | 비고 |
|---|---|---|
| 노드 표현 | ABC 베이스 클래스 + 상속 | 파라미터 메타와 카테고리를 클래스 속성으로 자연스럽게 표현 |
| 입력 모델 | 단일 입력 `DataFrame \| None → DataFrame` | Combine(MVP 1) 도입 시 재검토 |
| 파라미터 | Pydantic v2 BaseModel 서브클래스 (`ParamsBase`) | 런타임 검증 + JSON Schema 자동 생성 |
| 그래프 직렬화 | `{nodes: [...], edges: [...]}` | React Flow / n8n / AlphaForge 표준 |
| 등록 | `@register_node` 클래스 데코레이터 | 모듈 import 시 자동 등록 |
| 실행 정책 | Fail-fast (한 노드 실패 시 즉시 중단) | 1인 토이프로젝트 단순화 |
| 결과 반환 | 모든 노드의 결과 누적 + terminal 노드 식별 | 미래 미리보기 기능에 자연스럽게 확장 |

## 모듈 구조

`backend/src/swing_trader/` 하위에 `nodes/` 패키지 추가:

```
swing_trader/
├── main.py                    # 기존; API 라우터는 작업 단위 5에서 추가
└── nodes/
    ├── __init__.py            # 공개 API 재노출 (Node, register_node, Pipeline, PipelineSpec ...)
    ├── base.py                # Node 베이스, ParamsBase, NodeCategory enum
    ├── registry.py            # _REGISTRY dict, @register_node, get_node_class, list_nodes
    ├── pipeline.py            # NodeSpec, EdgeSpec, PipelineSpec, PipelineResult, Pipeline
    └── errors.py              # PipelineValidationError, NodeExecutionError
```

`nodes/library/`는 작업 단위 4에서 도입. 본 작업 단위에서는 만들지 않음.

각 파일의 책임:

- **`base.py`** — 다른 모든 모듈이 의존하는 핵심 계약. 외부 의존: pydantic, pandas만.
- **`registry.py`** — `base.Node`에만 의존. 글로벌 dict + 데코레이터 함수.
- **`pipeline.py`** — `base.Node` + `registry`에 의존. 그래프 검증과 실행 책임.
- **`errors.py`** — 모든 사용자 정의 예외. 다른 모듈에서 import.

## Node 베이스 클래스 (`base.py`)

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
    """모든 노드 파라미터 스키마의 베이스. 알 수 없는 키는 거부."""
    model_config = ConfigDict(extra="forbid")


class Node(ABC):
    # 서브클래스가 반드시 채워야 하는 클래스 속성
    type_name: str             # 그래프 JSON의 type 필드와 일치 (예: "box_breakout")
    category: NodeCategory
    display_name: str          # UI 표시용 한국어 이름
    Params: type[ParamsBase] = ParamsBase  # 파라미터 스키마

    def __init__(self, params: ParamsBase):
        self.params = params

    @abstractmethod
    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        """
        DataFrame in → DataFrame out.

        Source 노드: df=None 으로 호출됨. 무시하고 자체 데이터 생성.
        일반 노드(Filter/Score/Combine): df 가 반드시 주어짐.
        Output 노드: 입력을 받아 그대로 또는 변형해서 반환. 그래프 종착점에서 수집되어 UI로 전달.
        """
```

서브클래스 작성 예시(참고용, 작업 단위 4에서 실제 구현):

```python
@register_node
class BoxBreakoutFilterNode(Node):
    type_name = "box_breakout"
    category = NodeCategory.FILTER
    display_name = "박스권 돌파"

    class Params(ParamsBase):
        box_period: int = Field(60, ge=5, le=250, description="박스권 기간 (일)")
        breakout_pct: float = Field(5.0, ge=0.1, le=50.0, description="돌파 임계 (%)")

    def run(self, df: pd.DataFrame | None) -> pd.DataFrame:
        assert df is not None
        # 실제 박스권 돌파 필터링 로직
        return df_filtered
```

## 레지스트리 (`registry.py`)

```python
from .base import Node

_REGISTRY: dict[str, type[Node]] = {}


def register_node(cls: type[Node]) -> type[Node]:
    """클래스 데코레이터. import 시 글로벌 레지스트리에 등록."""
    if not getattr(cls, "type_name", None):
        raise ValueError(f"{cls.__name__}.type_name must be a non-empty string")
    if cls.type_name in _REGISTRY:
        raise ValueError(
            f"Duplicate node type_name: {cls.type_name} "
            f"(already registered as {_REGISTRY[cls.type_name].__name__})"
        )
    _REGISTRY[cls.type_name] = cls
    return cls


def get_node_class(type_name: str) -> type[Node]:
    if type_name not in _REGISTRY:
        raise KeyError(f"Unknown node type: {type_name}")
    return _REGISTRY[type_name]


def list_nodes() -> list[dict]:
    """라이브러리 메타 정보 목록. 작업 단위 5의 GET /nodes 가 그대로 반환."""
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
    """테스트 전용. 프로덕션 코드에서 호출 금지."""
    _REGISTRY.clear()
```

작업 단위 4에서 `nodes/library/__init__.py`가 모든 노드 모듈을 import하면 데코레이터가 발화되어 레지스트리가 채워진다. `clear_registry`는 테스트 격리를 위해 필요(데코레이터가 글로벌 상태를 수정하므로).

## Pipeline (`pipeline.py`)

### 직렬화 모델

```python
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
    """프론트가 보내는 JSON과 1:1 매핑."""
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]


class PipelineResult(BaseModel):
    """실행 결과. 모든 노드 결과를 records 형태로 직렬화."""
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]
```

`PipelineResult.node_results`의 값은 `DataFrame.to_dict(orient="records")` 결과. JSON-safe하도록 노드 구현체가 NaN/Decimal 등을 정리하는 책임을 진다(향후 helper로 표준화 가능).

### 실행 엔진

```python
import pandas as pd
from collections import defaultdict, deque
from .base import Node
from .registry import get_node_class
from .errors import PipelineValidationError, NodeExecutionError


class Pipeline:
    def __init__(self, spec: PipelineSpec):
        self.spec = spec
        self._adjacency: dict[str, list[str]] = {}  # source_id -> [target_id]
        self._reverse_adjacency: dict[str, list[str]] = {}  # target_id -> [source_id]
        self._instances: dict[str, Node] = {}
        self._validate()

    def _validate(self) -> None:
        """검증 단계 — 실행 전에 모든 정적 오류를 잡음."""
        node_ids = {n.id for n in self.spec.nodes}

        # 1) node id 중복 검사
        if len(node_ids) != len(self.spec.nodes):
            raise PipelineValidationError("Duplicate node id")

        # 2) edge의 source/target이 nodes에 존재
        for edge in self.spec.edges:
            if edge.source not in node_ids:
                raise PipelineValidationError(f"Edge source not found: {edge.source}")
            if edge.target not in node_ids:
                raise PipelineValidationError(f"Edge target not found: {edge.target}")

        # 3) 인접 리스트 구축
        self._adjacency = defaultdict(list)
        self._reverse_adjacency = defaultdict(list)
        for edge in self.spec.edges:
            self._adjacency[edge.source].append(edge.target)
            self._reverse_adjacency[edge.target].append(edge.source)

        # 4) 다중 입력 거부 (MVP 0 단일 입력 정책)
        for target_id, sources in self._reverse_adjacency.items():
            if len(sources) > 1:
                raise PipelineValidationError(
                    f"Node {target_id} has {len(sources)} inputs; MVP 0 supports single input only"
                )

        # 5) 각 노드의 type 검증 + 파라미터 검증 + 인스턴스화
        for node_spec in self.spec.nodes:
            try:
                cls = get_node_class(node_spec.type)
            except KeyError as e:
                raise PipelineValidationError(str(e)) from e
            try:
                params = cls.Params(**node_spec.params)
            except Exception as e:
                raise PipelineValidationError(
                    f"Invalid params for node {node_spec.id} ({node_spec.type}): {e}"
                ) from e
            self._instances[node_spec.id] = cls(params)

        # 6) 사이클 검출 (위상 정렬 시도)
        self._topological_order = self._topological_sort(node_ids)

    def _topological_sort(self, node_ids: set[str]) -> list[str]:
        in_degree = {nid: len(self._reverse_adjacency[nid]) for nid in node_ids}
        queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
        order: list[str] = []
        while queue:
            nid = queue.popleft()
            order.append(nid)
            for next_id in self._adjacency[nid]:
                in_degree[next_id] -= 1
                if in_degree[next_id] == 0:
                    queue.append(next_id)
        if len(order) != len(node_ids):
            raise PipelineValidationError("Cycle detected in pipeline graph")
        return order

    def run(self) -> PipelineResult:
        """위상 정렬 순서대로 모든 노드 실행. 한 노드라도 실패 시 즉시 중단."""
        results: dict[str, pd.DataFrame] = {}

        for nid in self._topological_order:
            node = self._instances[nid]
            incoming = self._reverse_adjacency[nid]
            df_in: pd.DataFrame | None
            if len(incoming) == 0:
                df_in = None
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
            node_results={nid: df.to_dict(orient="records") for nid, df in results.items()},
            terminal_node_ids=terminal_ids,
        )
```

## 직렬화 예시 (참고)

작업 단위 4·6에서 사용할 입력 JSON 모양:

```json
{
  "nodes": [
    {"id": "n1", "type": "kospi200", "params": {}},
    {"id": "n2", "type": "box_breakout", "params": {"box_period": 60, "breakout_pct": 5}},
    {"id": "n3", "type": "result_list", "params": {}}
  ],
  "edges": [
    {"source": "n1", "target": "n2"},
    {"source": "n2", "target": "n3"}
  ]
}
```

실행 결과 응답:

```json
{
  "node_results": {
    "n1": [{"ticker": "005930", "name": "삼성전자"}, ...],
    "n2": [{"ticker": "005930", "name": "삼성전자"}, ...],
    "n3": [{"ticker": "005930", "name": "삼성전자"}, ...]
  },
  "terminal_node_ids": ["n3"]
}
```

## 에러 처리 (`errors.py`)

```python
class PipelineValidationError(Exception):
    """그래프 검증 단계 실패. 작업 단위 5의 API는 400으로 응답."""


class NodeExecutionError(Exception):
    """노드 run() 실행 중 예외 발생. 작업 단위 5의 API는 500으로 응답."""
    def __init__(self, node_id: str, node_type: str, cause: Exception):
        self.node_id = node_id
        self.node_type = node_type
        self.cause = cause
        super().__init__(f"Node {node_id} ({node_type}) failed: {cause}")
```

## 테스트 전략

본 작업 단위는 추상화만 있으므로 단위 테스트 + 통합 테스트 모두 **더미 노드**로 수행.

### 더미 노드 (테스트 전용)

`backend/tests/nodes/conftest.py` 또는 `backend/tests/nodes/_dummies.py`:

- `DummySource` — 고정 DataFrame 2~3행 반환 (Source 흉내)
- `DummyAddColumn` — 입력 받아 `score_dummy` 컬럼 추가 (Score 흉내)
- `DummyDropRows` — 입력 받아 특정 조건 행 삭제 (Filter 흉내)
- `DummyOutput` — 입력 그대로 반환 (Output 흉내)
- `DummyFailing` — 항상 예외 던짐 (NodeExecutionError 검증용)

각 테스트 시작 전 `clear_registry()` 호출하여 글로벌 상태 격리.

### 필수 테스트 케이스

1. **레지스트리**
   - `@register_node`로 등록 후 `get_node_class` 가 같은 클래스 반환
   - `list_nodes`가 모든 등록 클래스의 메타 + JSON Schema 반환
   - 중복 `type_name` 등록 시 ValueError
   - `type_name`이 빈 문자열이면 ValueError
   - 알 수 없는 type 조회 시 KeyError

2. **PipelineSpec / NodeSpec 직렬화**
   - JSON dict → `PipelineSpec` 파싱 정상
   - 빈 nodes 리스트도 정상 (실행은 검증/순회 단계가 모두 무 op)

3. **Pipeline 검증 (PipelineValidationError 발생)**
   - 중복 node id
   - edge source/target 미존재
   - 다중 입력 (한 target에 들어오는 source 2개 이상)
   - 알 수 없는 type
   - 잘못된 params (스키마 위반: 타입 안 맞음, 범위 위반, 알 수 없는 키)
   - 사이클 (A→B→A)

4. **Pipeline 실행 (단순 선형)**
   - `DummySource → DummyAddColumn → DummyOutput` 3노드 실행
   - `node_results` 키 3개, terminal `["n3"]`
   - 컬럼 추가가 다음 노드까지 전달됨

5. **Pipeline 실행 (분기)**
   - `DummySource → DummyOutput1` + `DummySource → DummyAddColumn → DummyOutput2`
   - terminal 노드 2개
   - 각 분기의 결과가 독립적

6. **노드 실행 실패**
   - `DummyFailing`이 중간에 있는 파이프라인 실행 시 `NodeExecutionError`
   - 에러에 `node_id`, `node_type`, `cause` 포함

7. **위상 정렬 순서 비결정성 허용**
   - 노드들이 독립이면 어떤 순서든 통과 (`set(terminal_node_ids)` 로 비교)

## 의도적 제외 사항 (YAGNI)

- **다중 입력 / 명명 포트** — Combine 노드 도입(MVP 1) 시 결정
- **메타 노드 베이스 (`MetaNode`)** — Backtest(MVP 2) 시점에 별도 추상화. 본 작업 단위의 `Node`는 일반 노드 전용.
- **노드 결과 캐싱** — MVP 1의 미리보기 도입 시
- **DataFrame 스키마 강제 검증** — 각 노드가 `ticker` 컬럼 가정. 위반은 KeyError로 자연스럽게 드러남
- **비동기/병렬 실행** — 노드 수 적고 1인 토이
- **노드 진행률 콜백** — 추후
- **파이프라인 영속화 (저장/불러오기 DB)** — MVP 후반
- **노드 입력 DataFrame 사본 정책 (mutate 방지)** — 현재는 호출 규약상 노드가 mutate하지 않기로 약속(문서로만)

## 후속 작업 단위와의 연결

- **작업 단위 3 (데이터 소스)**: `DataSource` 인터페이스를 `nodes/`와 독립적으로 추가(`swing_trader/data_sources/`). Source 노드가 이를 주입받아 사용.
- **작업 단위 4 (노드 3개)**: `nodes/library/` 추가 + 3개 클래스 구현. `@register_node` 데코레이터로 자동 등록. 본 작업 단위의 추상화가 그대로 적용 가능해야 함.
- **작업 단위 5 (FastAPI API)**: `main.py`에 `GET /nodes` (→ `list_nodes()`), `POST /pipeline/run` (→ `PipelineSpec` 파싱 → `Pipeline(spec).run()`) 추가. 에러는 `PipelineValidationError` → 400, `NodeExecutionError` → 500 매핑.
- **작업 단위 6 (프론트 캔버스)**: 위 직렬화 예시 형태의 JSON을 만들어 `/api/pipeline/run`에 POST.

## 위험 및 메모

- **글로벌 레지스트리의 테스트 격리**: 테스트끼리 등록 충돌이 나지 않도록 fixture에서 `clear_registry()` 사용.
- **Pydantic v2 `model_json_schema()` 형태**: 작업 단위 5에서 프론트가 그대로 받음. 스키마 구조가 OpenAPI/JSON Schema 표준에 맞는지 작업 단위 5 통합 시 검증.
- **DataFrame → records 변환 비용**: 1000 종목 × 10 컬럼 = 10000개 dict 생성. MVP 0 규모에서는 무해. 후반에 streaming/페이지네이션 고려 가능.
- **Source 노드가 `df=None`을 받는 약속**: assert로 강제하지 않음. 노드 구현체가 알아서 처리. 위반 시 KeyError로 드러남.
