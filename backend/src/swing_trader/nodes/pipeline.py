from __future__ import annotations

import math
import threading
from collections import defaultdict, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Literal, get_args

import pandas as pd
from pydantic import BaseModel, Field

from .base import ExecutionContext, MetaNode, NodeCategory
from .errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineCancelledError,
    PipelineValidationError,
)
from .progress import restore_sink, set_sink
from .registry import get_node_class

ProgressCallback = Callable[[dict[str, Any]], None]


def format_param_error(exc: Exception) -> str:
    """파라미터 검증 실패를 사람이 읽을 한 줄로.

    pydantic ValidationError 를 그대로 문자열화하면 입력값 dict 덤프와
    errors.pydantic.dev URL 까지 화면에 쏟아진다. 사용자가 알아야 하는 것은
    "어느 필드가 왜 틀렸나" 뿐이므로 그것만 추린다.

    - 필드 오류      → ``interval: 1 이상이어야 합니다``
    - 모델 검증 오류 → ``end_date는 start_date 이상``  (loc 이 비어 있음)
    """
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    try:
        details = errors()
    except Exception:  # pragma: no cover - pydantic 외 객체 방어
        return str(exc)

    messages: list[str] = []
    for detail in details:
        message = str(detail.get("msg", "")).strip()
        # model_validator 가 ValueError 를 던지면 pydantic 이 접두를 붙인다.
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        location = ".".join(str(part) for part in detail.get("loc", ()))
        if location:
            messages.append(f"{location}: {message}")
        else:
            messages.append(message)

    if not messages:
        return str(exc)
    return " / ".join(messages)

# 같은 레벨(상호 비의존) 노드 동시 실행 상한. pykrx는 네트워크 I/O 바운드라
# 스레드가 GIL에도 효과적.
_MAX_WORKERS = 4


def _df_to_json_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame → records dict 변환 + NaN/Inf → None 치환.

    JS JSON은 NaN/Infinity를 모르므로 (Unexpected token N), 직렬화 전에
    None으로 sanitize — 데이터 부족 종목(예: VolumeScore의 직전 평균 0)이
    웹소켓 emit을 깨뜨리지 않도록.
    """
    records: list[dict[str, Any]] = df.to_dict(orient="records")
    for row in records:
        for k, v in row.items():
            if isinstance(v, float) and not math.isfinite(v):
                row[k] = None
    return records


class NodeSpec(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    disabled: bool = False
    """우회(bypass) — 노드를 지우지 않고 층만 뺀다 (.scratch/product-benchmark/issues/07).

    True면 실행기가 이 노드를 실행하지 않고 **상류 DataFrame을 그대로 하류로
    통과**시킨다(데이터 소스 무호출). 기본 False라 ``disabled`` 키가 없는 기존
    저장 워크스페이스·런 스냅샷과 완전 하위호환. source/combine/meta는 통과
    의미가 정의되지 않아 금지 (``forbidden_bypass_nodes``).
    """


RoleName = Literal["발굴", "퇴출", "타점", "청산"]

# ── timeframe 계약 (ADR 0013) ───────────────────────────────────────────────
#
# 스키마는 넓게 선언하고(어떤 전략이든 담는 그릇), 런타임 지원은 좁게 판정한다.
# "1m"은 의도적 제외 — 종목당 ~800콜/년이라 관심종목 한정으로도 볼륨이 성립하지
# 않는다(설계문서 2026-08-25 §2-1). 30/60/5m은 1m이 아니라 15m 원본이 아닌
# **1m 원본 리샘플 파생**이라 15m 지원 이후 저비용.
Timeframe = Literal["D", "60m", "30m", "15m", "5m"]

#: 백테스트 엔진이 **실제로 실행할 수 있는** timeframe. 스키마 선언(Timeframe)과
#: 분리한 이유가 이 가드의 존재 이유다 — 엔진 없이 스키마만 열어 두면 "일봉
#: 조합을 초단타로 포장해도 아무도 거부하지 않는" 조용한 오해가 생긴다.
#: "15m"은 S5(2026-08-25)에서 개방 — 데이터(S2)·엔진(S3)·어휘(S4)·배선(S5)이
#: 갖춰진 뒤에야 열렸다. 5/30/60m은 리샘플 파생이라 검증 후 저비용 개방 가능.
SUPPORTED_TIMEFRAMES: frozenset[str] = frozenset({"D", "15m"})

#: 사람이 읽는 timeframe 이름 — 에러·경고 문구용.
TIMEFRAME_LABELS: dict[str, str] = {
    "D": "일봉",
    "60m": "60분봉",
    "30m": "30분봉",
    "15m": "15분봉",
    "5m": "5분봉",
}


class EdgeSpec(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    target_port: RoleName | None = None
    """메타노드 진입 엣지의 역할 포트(발굴/퇴출/타점/청산). None=발굴 (후방호환).
    일반 노드 간 엣지에선 무시된다 (ADR 0008 슬라이스 1)."""


class PipelineSpec(BaseModel):
    nodes: list[NodeSpec]
    edges: list[EdgeSpec]
    reference_time: date | None = None
    """Live 모드는 ``None``(``date.today()``로 해석). Backtest 모드 외에도 클라이언트가
    명시적 시점 분석을 원할 때 사용 가능."""
    timeframe: Timeframe = "D"
    """이 파이프라인의 실행 봉 단위 (ADR 0013). 필드 부재 = "D"(일봉) — 기존
    저장 워크스페이스·시드·런 스냅샷과 완전 하위호환(``disabled`` 선례).
    직렬화 규약: 기본값 "D"면 클라이언트가 키를 생략한다(바이트 동일 유지)."""


class PipelineResult(BaseModel):
    node_results: dict[str, list[dict[str, Any]]]
    terminal_node_ids: list[str]


# 우회(bypass) 금지 카테고리 — "무엇을 통과시킬지"가 정의되지 않는 자리들.
#   source  : 입력이 없어 통과 의미 자체가 없음
#   combine : 여러 입력 중 무엇을 통과시킬지가 임의적
#   meta    : 하위 파이프라인 전체(시점 순회)의 의미가 무너짐
#
# ⚠️ 계약: **여기서 빠진(=우회 허용) 카테고리는 전부 ``max_inputs == 1``이어야
# 한다.** ``Pipeline._bypass_node``가 상류를 하나만 통과시키는 근거가 바로 이것
# ("무엇을" 고를 필요가 없다 = 상류가 유일하다). 다입력 카테고리를 이 집합에서
# 빼면 조용히 첫 상류만 흘러간다. 테스트가 지킨다:
# ``tests/nodes/library/test_register.py::test_bypass_allowed_categories_are_single_input``
BYPASS_FORBIDDEN_CATEGORIES = frozenset(
    {NodeCategory.SOURCE, NodeCategory.COMBINE, NodeCategory.META}
)


@dataclass(frozen=True)
class BypassViolation:
    """우회 금지 카테고리인데 ``disabled=True``로 표시된 노드."""

    node_id: str
    node_type: str
    category: str


def forbidden_bypass_nodes(spec: PipelineSpec) -> list[BypassViolation]:
    """스펙에서 우회가 금지된 노드 목록. 미등록 타입은 기존 "Unknown node
    type" 검증에 맡기고 여기선 건너뛴다(에러 사유가 뒤바뀌지 않도록)."""
    out: list[BypassViolation] = []
    for n in spec.nodes:
        if not n.disabled:
            continue
        try:
            cls = get_node_class(n.type)
        except KeyError:
            continue
        if cls.category in BYPASS_FORBIDDEN_CATEGORIES:
            out.append(
                BypassViolation(
                    node_id=n.id, node_type=n.type, category=cls.category.value
                )
            )
    return out


def format_bypass_violations(violations: list[BypassViolation]) -> str:
    listed = ", ".join(
        f"{v.node_id}({v.node_type}, {v.category})" for v in violations
    )
    return (
        f"우회(bypass)할 수 없는 노드가 우회로 표시됐습니다: {listed}. "
        "source/combine/meta는 통과시킬 입력이 정의되지 않습니다."
    )


# ── 거래 평면 실행 모드 (이슈 15 C항) ───────────────────────────────────────
#
# Trade 노드의 mode 중 **주문을 내는** 것들. `백테스트`는 순수 시뮬레이션이라
# 여기 없다 — 분석 평면이고 멤버에게 완전히 열려 있어야 한다(PRD).
#   실테스트 : KIS 모의계좌에 실제 주문. 계좌는 `.env` 한 벌 = 소유자 것.
#   실운영   : ADR 0006 하드가드로 **전원** 차단(소유자 포함). 여기 넣는 이유는
#             멤버에게 "소유자 전용"이 아니라 "차단됨"이 보이면 안 되어서가
#             아니라, 사유가 무엇이든 실행 전에 걸러야 하기 때문이다.
ORDER_PLACING_TRADE_MODES = frozenset({"실테스트", "실운영"})


@dataclass(frozen=True)
class OwnerOnlyNode:
    """소유자만 실행할 수 있는 노드 — 어느 노드가 어떤 모드라서인지."""

    node_id: str
    mode: str


def owner_only_trade_nodes(spec: PipelineSpec) -> list[OwnerOnlyNode]:
    """스펙에서 주문을 내는 Trade 노드들. 비어 있으면 누구나 실행 가능.

    노드 파라미터를 pydantic으로 파싱하지 않고 원본 dict를 본다 —
    **파라미터가 잘못된 스펙도 판정 대상**이어야 하기 때문이다. 검증 실패를
    먼저 내보내면 "고쳐서 다시 내면 통과하나?"라는 오해를 부른다.
    우회(disabled)도 봐주지 않는다: 우회는 실행기가 해석하는 값이고, 여기서
    믿어 주면 "우회로 표시했다가 곧바로 해제"가 통과 경로가 된다.
    """
    out: list[OwnerOnlyNode] = []
    for n in spec.nodes:
        if n.type != "trade":
            continue
        mode = str((n.params or {}).get("mode", "백테스트"))
        if mode in ORDER_PLACING_TRADE_MODES:
            out.append(OwnerOnlyNode(node_id=n.id, mode=mode))
    return out


def format_owner_only_violations(violations: list[OwnerOnlyNode]) -> str:
    listed = ", ".join(f"{v.node_id}(mode={v.mode})" for v in violations)
    return (
        f"소유자만 실행할 수 있는 노드가 있습니다: {listed}. "
        "실테스트·실운영은 소유자의 증권 계좌에 실제 주문을 내는 거래 평면이라 "
        "소유자 계정에서만 실행됩니다 — mode를 백테스트로 바꾸면 그대로 "
        "실행할 수 있습니다."
    )


def ai_run_violation_message(spec: PipelineSpec) -> str | None:
    """앱 내 AI가 이 스펙을 실행해도 되는가 — 백테스트가 아니면 사유 (연구실 설계 §4).

    ``owner_only_violation_message``를 재사용할 수 **없다**: 그쪽은 소유자에게
    언제나 ``None``을 돌려준다. AI는 소유자 세션에서 도는 대리인이므로 그
    가드를 그대로 태우면 모의계좌 주문이 통과한다. 판정 대상(원본 dict 순회)은
    같지만 결론이 다르다 — 비-백테스트 모드는 **주체와 무관하게** 거부.

    우회(disabled)를 봐주지 않는 것도 같은 이유다: 우회는 실행기가 해석하는
    값이라, 여기서 믿어 주면 "우회로 표시했다가 곧바로 해제"가 통과 경로가 된다.
    """
    violations = owner_only_trade_nodes(spec)
    if not violations:
        return None
    listed = ", ".join(f"{v.node_id}(mode={v.mode})" for v in violations)
    return (
        f"AI는 백테스트만 실행할 수 있습니다 — 주문을 내는 노드가 있습니다: {listed}. "
        "실테스트·실운영은 사용자가 직접 실행하거나 자동매매로 활성화해야 합니다."
    )


def bypassed_node_ids(spec: PipelineSpec) -> list[str]:
    """우회 상태인 노드 id — 자동매매 활성 스펙 가드 등 경계에서 사용."""
    return [n.id for n in spec.nodes if n.disabled]


# ── 실테스트(무인)가 실행하지 않는 역할 배선 ────────────────────────────────
#
# ``SubPipelineRunner.run_at``(이 파일 아래)은 **발굴 역할 하나만** 돌린다.
# 실테스트 경로(`TradeNode._enter_top1`)는 그 ``run_at`` 하나로 도는 구조라
# (ADR 0008 슬라이스 3 §4·슬라이스 4 §5 「실테스트는 4역할 미적용」) 타점·퇴출·
# 청산 포트에 배선한 노드는 **조용히 무시된다**. 사용자는 백테스트로 검증한
# 전략을 활성화했다고 믿는데 계좌에서는 타점 없는 발굴-즉시진입 변형이 돈다 —
# 이 저장소의 진단이 그 변형 계열(고점 추격)을 −14%로 측정했고 눌림 타점을
# −4%로 측정했다. 실테스트 4역할 배선은 실거래 watchlist 영속이 선행 필요한
# 별도 작업이고, 그때까지의 방어는 **숨기지 않는 것**이다: 활성 스펙 경계와
# 주문 직전 노드가 이 배선을 거부한다.
DISCOVERY_ROLE: RoleName = "발굴"

#: 실테스트가 실행하지 **않는** 역할. ``RoleName``에서 발굴만 뺀 나머지라
#: 새 역할이 추가되면 자동으로 "미실행"에 들어간다 — 실테스트가 그 역할을
#: 실제로 돌리게 될 때 명시적으로 빼는 것이 안전한 방향이다.
UNRUN_PAPER_ROLES: frozenset[str] = frozenset(get_args(RoleName)) - {DISCOVERY_ROLE}

#: 역할 sub-pipeline 안에서만 의미가 있는 노드 타입 — 엔진이 watchlist/positions
#: 를 주입해 줘야 행이 나온다. 발굴 역할 안에 있으면 주입이 없어 **빈
#: DataFrame**을 방출한다(`sources.py` WatchlistSourceNode/PositionsSourceNode).
#: 프론트 ``buildPipelineSpec``이 ``target_port``를 싣지 않아 역할 배선이 발굴로
#: 납작해진 스펙까지 이 목록으로 잡힌다.
#: 계약은 ``tests/nodes/test_role_wiring.py``가 지킨다(레지스트리에 실재하는
#: 타입만 담긴다 — 이름이 바뀌면 이 집합이 조용히 비어 버리는 것을 막는다).
ROLE_ONLY_NODE_TYPES: frozenset[str] = frozenset(
    {"watchlist_source", "positions_source", "liquidation_signal"}
)


@dataclass(frozen=True)
class UnrunRoleWiring:
    """실테스트 Trade 노드에 매달렸지만 무인 경로가 실행하지 않는 것.

    ``role``이 있으면 역할 포트 배선(엣지 ``target_port``), ``None``이면 역할
    전용 노드가 발굴 상류에 섞여 있는 경우다.
    """

    node_id: str
    node_type: str
    role: str | None


def paper_trade_node_ids(spec: PipelineSpec) -> set[str]:
    """스펙에서 mode=실테스트인 Trade 노드 id 집합.

    ``owner_only_trade_nodes``와 같은 이유로 파라미터를 pydantic으로 파싱하지
    않고 원본 dict를 본다 — 파라미터가 잘못된 스펙도 판정 대상이어야 한다.
    """
    return {
        n.id
        for n in spec.nodes
        if n.type == "trade"
        and str((n.params or {}).get("mode", "백테스트")) == "실테스트"
    }


def _ancestor_ids(spec: PipelineSpec, targets: set[str]) -> set[str]:
    """``targets``로 흘러드는 모든 상류 노드 id (targets 자신 제외)."""
    upstream: dict[str, list[str]] = defaultdict(list)
    for e in spec.edges:
        upstream[e.target].append(e.source)
    seen: set[str] = set()
    stack = [src for t in targets for src in upstream[t]]
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        stack.extend(upstream[nid])
    return seen - targets


def unrun_role_wiring(spec: PipelineSpec) -> list[UnrunRoleWiring]:
    """실테스트 Trade 노드가 있는 스펙에서 **배선했는데 안 도는** 것들.

    실테스트 Trade 노드가 없으면 빈 목록 — 백테스트(분석 평면)는 4역할을 전부
    실행하므로 여기서 아무것도 막지 않는다.
    """
    paper_ids = paper_trade_node_ids(spec)
    if not paper_ids:
        return []
    types_by_id = {n.id: n.type for n in spec.nodes}
    order = {n.id: i for i, n in enumerate(spec.nodes)}
    found: dict[str, UnrunRoleWiring] = {}
    for e in spec.edges:
        if e.target in paper_ids and e.target_port in UNRUN_PAPER_ROLES:
            found[e.source] = UnrunRoleWiring(
                node_id=e.source,
                node_type=types_by_id.get(e.source, "?"),
                role=e.target_port,
            )
    for nid in _ancestor_ids(spec, paper_ids):
        if nid in found:
            continue
        node_type = types_by_id.get(nid, "?")
        if node_type in ROLE_ONLY_NODE_TYPES:
            found[nid] = UnrunRoleWiring(
                node_id=nid, node_type=node_type, role=None
            )
    return sorted(found.values(), key=lambda v: order.get(v.node_id, 0))


def format_unrun_role_wiring(violations: list[UnrunRoleWiring]) -> str:
    listed = ", ".join(
        f"{v.node_id}({v.node_type}"
        + (f", {v.role} 역할)" if v.role else ", 역할 전용 노드)")
        for v in violations
    )
    return (
        f"무인(실테스트) 경로는 **발굴 역할만** 실행합니다 — 다음 배선은 "
        f"실행되지 않고 조용히 무시됩니다: {listed}. 백테스트로 검증한 "
        "타점·퇴출·청산이 계좌에서는 돌지 않으므로(발굴→즉시진입 변형이 된다) "
        "활성 스펙으로 받지 않습니다. 청산은 Trade 노드의 stop_loss_pct·"
        "take_profit_pct·account_stop_pct 파라미터로 배선하고, 타점·퇴출은 "
        "발굴 역할 안으로 옮기세요 (실테스트 4역할 지원은 실거래 watchlist "
        "영속이 선행 필요한 후속 작업 — ADR 0008 「함의」)."
    )


# ── timeframe 정직 가드 (ADR 0013) ──────────────────────────────────────────


@dataclass(frozen=True)
class TimeframeViolation:
    """스펙 timeframe과 실행 능력·노드 계약의 불일치.

    kind:
      - ``unsupported_timeframe``: 엔진이 그 봉 단위를 아직 못 돌린다 (규칙 1)
      - ``node_timeframe``: 노드가 스펙 timeframe을 지원하지 않는다 (규칙 2)
      - ``timing_port``: intraday 스펙인데 타점 역할에 intraday-capable 노드가
        없다 — 일봉 노드만으로 "초단타"를 흉내내는 경로의 차단 (규칙 3)
    """

    kind: Literal[
        "unsupported_timeframe",
        "node_timeframe",
        "timing_port",
        "full_market_intraday",
    ]
    message: str
    node_id: str | None = None
    node_type: str | None = None


#: 전시장 스캔 소스 타입 — intraday 스펙에서 이 하류의 실행-봉 노드는 거부
#: (전시장 × 분봉 = 콜 볼륨상 물리 불가, ADR 0014. 분봉 매매는 관심종목 한정).
FULL_MARKET_SOURCE_TYPES: frozenset[str] = frozenset({"all_market"})


def timeframe_violations(
    spec: PipelineSpec,
    *,
    supported: frozenset[str] | None = None,
    full_market_types: frozenset[str] | None = None,
) -> list[TimeframeViolation]:
    """스펙의 timeframe 계약 위반 목록. 비어 있으면 통과.

    미등록 노드 타입은 기존 "Unknown node type" 검증에 맡기고 건너뛴다
    (``forbidden_bypass_nodes``와 같은 규약 — 에러 사유가 뒤바뀌지 않도록).
    ``disabled``(우회) 노드도 건너뛴다 — 실행되지 않는 노드의 시간축은 물을
    것이 없고, 우회를 풀면 저장·실행 경로가 다시 검증한다.

    ``supported``를 주입받는 이유: SUPPORTED_TIMEFRAMES가 넓어지는 S5 시점의
    규칙 2·3 동작을 지금 테스트로 고정해 두기 위함 (기본값이 프로덕션 값).
    """
    # 기본값을 호출 시점에 해석 — 모듈 상수를 교체(테스트 monkeypatch·S5
    # 개방)하면 모든 경로(Pipeline 검증 포함)가 즉시 따라온다.
    if supported is None:
        supported = SUPPORTED_TIMEFRAMES
    if full_market_types is None:
        full_market_types = FULL_MARKET_SOURCE_TYPES
    tf = spec.timeframe
    label = TIMEFRAME_LABELS.get(tf, tf)
    if tf not in supported:
        supported_listed = ", ".join(
            f"{t}({TIMEFRAME_LABELS.get(t, t)})" for t in sorted(supported)
        )
        return [
            TimeframeViolation(
                kind="unsupported_timeframe",
                message=(
                    f"timeframe '{tf}'({label})은 아직 백테스트 엔진이 지원하지 "
                    f"않습니다. 현재 지원: {supported_listed}. 분봉 실행은 로드맵 "
                    "단계입니다(ADR 0013) — 이 전략이 필요하면 create_dev_issue로 "
                    "개발 백로그에 기안하고, 지금은 일봉으로 표현 가능한 대안"
                    "(예: 짧은 hold_days 스윙)을 초단타와 구분해 검토하세요."
                ),
            )
        ]

    out: list[TimeframeViolation] = []
    classes: dict[str, type] = {}
    spec_types = {n.id: n.type for n in spec.nodes}
    for n in spec.nodes:
        if n.disabled:
            continue
        try:
            cls = get_node_class(n.type)
        except KeyError:
            continue
        classes[n.id] = cls
        if tf not in cls.supported_timeframes:
            out.append(
                TimeframeViolation(
                    kind="node_timeframe",
                    message=f"{n.id}({n.type})",
                    node_id=n.id,
                    node_type=n.type,
                )
            )

    if tf != "D":
        # 규칙 3 — intraday 스펙의 메타(Trade) 노드는 타점 역할 서브그래프에
        # **실행 봉 데이터를 읽는**(data_timeframe="execution") 노드가 최소 1개
        # 있어야 한다. supported만으론 부족하다 — 일봉 게이트가 15m 스펙 존재를
        # '허용'해도 일봉 데이터로는 하루 안의 매수 시점을 판정할 수 없고, 그걸
        # 타점이라 부르면 일봉으로 초단타를 흉내내는 오해가 되살아난다. 타점이
        # 빈통과(전부 진입)여도 마찬가지(발굴 즉시진입 = 사실상 일봉).
        meta_ids = {
            nid for nid, cls in classes.items() if cls.category is NodeCategory.META
        }
        for mid in sorted(meta_ids):
            timing_sources = {
                e.source for e in spec.edges if e.target == mid and e.target_port == "타점"
            }
            subgraph = timing_sources | _ancestor_ids(spec, timing_sources)
            capable = any(
                classes[nid].data_timeframe == "execution"
                and tf in classes[nid].supported_timeframes
                for nid in subgraph
                if nid in classes
            )
            if not capable:
                out.append(
                    TimeframeViolation(
                        kind="timing_port",
                        message=(
                            f"{mid}: timeframe '{tf}'({label}) 스펙은 타점 역할에 "
                            f"{label} 데이터를 읽는 노드(data_timeframe="
                            "execution)가 최소 1개 필요합니다 — 일봉 데이터만으로"
                            "는 하루 안의 매수 시점을 판정할 수 없습니다. "
                            "read_node_catalog의 timeframes·data_timeframe "
                            "필드로 지원 노드를 확인하세요."
                        ),
                        node_id=mid,
                    )
                )

        # 규칙 4 — 전시장 소스 하류의 실행-봉 노드 금지. 분봉은 종목당 콜
        # 볼륨이 커(1분봉 기준 종목당 ~800콜/년) 전시장 스캔이 물리적으로
        # 성립하지 않는다 — 관심종목 한정이 어휘 수준에서 강제된다. 전시장
        # 발굴(일봉 게이트) 자체는 정당 — EOD 1회 일봉 스캔은 기존 비용.
        full_market_ids = {
            n.id
            for n in spec.nodes
            if not n.disabled and n.type in full_market_types
        }
        if full_market_ids:
            downstream: dict[str, list[str]] = defaultdict(list)
            for e in spec.edges:
                downstream[e.source].append(e.target)
            seen: set[str] = set()
            stack = list(full_market_ids)
            while stack:
                nid = stack.pop()
                for nxt in downstream[nid]:
                    if nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            for nid in sorted(seen):
                cls = classes.get(nid)
                if cls is not None and cls.data_timeframe == "execution":
                    out.append(
                        TimeframeViolation(
                            kind="full_market_intraday",
                            message=(
                                f"{nid}({spec_types.get(nid, '?')}): 전시장 소스 "
                                f"하류에서 {label} 데이터를 읽습니다 — 전시장 × "
                                "분봉 스캔은 KIS 콜 볼륨상 불가합니다(ADR 0014). "
                                "분봉 판정 노드는 관심종목 한정 소스"
                                "(custom_tickers·watchlist) 아래에만 두세요."
                            ),
                            node_id=nid,
                            node_type=spec_types.get(nid),
                        )
                    )
    return out


def format_timeframe_violations(violations: list[TimeframeViolation]) -> str:
    parts: list[str] = []
    for v in violations:
        if v.kind == "unsupported_timeframe":
            parts.append(v.message)
    node_violations = [v for v in violations if v.kind == "node_timeframe"]
    if node_violations:
        listed = ", ".join(v.message for v in node_violations)
        parts.append(
            f"다음 노드는 이 스펙의 timeframe을 지원하지 않습니다: {listed}. "
            "노드별 지원 봉 단위는 노드 카탈로그의 timeframes 필드에 있습니다."
        )
    for v in violations:
        if v.kind in ("timing_port", "full_market_intraday"):
            parts.append(v.message)
    return " / ".join(parts)


#: 초단타류 자연어 라벨 — timeframe="D" 스펙에 붙으면 오해 신호 (규칙 5).
#: 자연어라 하드 차단은 불가능하다(검증할 수 없는 표면) — 소프트 경고가 상한이고
#: 이 잔여 한계는 ADR 0013에 명기돼 있다.
INTRADAY_LABEL_KEYWORDS: tuple[str, ...] = (
    "초단타",
    "단타",
    "스캘핑",
    "스켈핑",
    "분봉",
    "데이트레이딩",
    "데이 트레이딩",
    "scalping",
    "scalp",
    "intraday",
    "day trading",
    "daytrading",
)


def timeframe_label_warning(spec: PipelineSpec, *texts: str | None) -> str | None:
    """이름/라벨/설명에 초단타류 표현 + timeframe="D"면 경고 문구, 아니면 None.

    저장을 막지 않는다 — 라벨은 사용자의 언어라 강제할 수 없다. 대신 "이
    스펙은 일봉으로 실행된다"는 사실을 저장 시점에 정직하게 되돌려 준다.
    """
    if spec.timeframe != "D":
        return None
    lowered = [t.casefold() for t in texts if t]
    for kw in INTRADAY_LABEL_KEYWORDS:
        if any(kw in t for t in lowered):
            return (
                f"이름/설명에 초단타류 표현({kw!r})이 있지만 이 스펙의 timeframe은 "
                "D(일봉)입니다 — 하루 안의 여러 매매가 아니라 하루 1스텝(발굴→익일 "
                "진입)으로 실행됩니다. 분봉 실행은 아직 미지원(ADR 0013)이므로 이 "
                "라벨은 백테스트 결과를 초단타 성과로 오독하게 만들 수 있습니다."
            )
    return None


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

        tf_violations = timeframe_violations(self.spec)
        if tf_violations:
            raise PipelineValidationError(format_timeframe_violations(tf_violations))

        for edge in self.spec.edges:
            self._adjacency[edge.source].append(edge.target)
            self._reverse_adjacency[edge.target].append(edge.source)

        for node_spec in self.spec.nodes:
            try:
                cls = get_node_class(node_spec.type)
            except KeyError as e:
                raise PipelineValidationError(f"Unknown node type: {node_spec.type}") from e
            try:
                params = cls.Params(**node_spec.params)
            except Exception as e:
                raise PipelineValidationError(
                    f"{node_spec.id} ({node_spec.type}) 파라미터 오류: "
                    f"{format_param_error(e)}"
                ) from e
            incoming_count = len(self._reverse_adjacency[node_spec.id])
            if incoming_count < cls.min_inputs:
                raise PipelineValidationError(
                    f"Node {node_spec.id} ({node_spec.type}) needs at least "
                    f"{cls.min_inputs} inputs, got {incoming_count}"
                )
            if cls.max_inputs is not None and incoming_count > cls.max_inputs:
                raise PipelineValidationError(
                    f"Node {node_spec.id} ({node_spec.type}) accepts at most "
                    f"{cls.max_inputs} inputs, got {incoming_count}"
                )
            self._instances[node_spec.id] = cls(params)

        violations = forbidden_bypass_nodes(self.spec)
        if violations:
            raise PipelineValidationError(format_bypass_violations(violations))
        self._bypassed = {n.id for n in self.spec.nodes if n.disabled}

        self._topological_order = self._topological_sort(node_ids)
        self._levels = self._topological_levels(node_ids)
        self._skip_at_toplevel = self._compute_skip_set(node_ids)

    def _topological_levels(self, node_ids: set[str]) -> list[list[str]]:
        """위상 레벨로 묶음 — 같은 레벨 노드는 상호 의존이 없어 동시 실행 가능.

        레벨 L은 모든 입력이 레벨 < L에서 완료되는 노드들. 레벨 순서는 순차,
        레벨 내부는 병렬. (Cycle은 _topological_sort에서 이미 검출)
        """
        in_degree = {nid: len(self._reverse_adjacency[nid]) for nid in node_ids}
        current = sorted([nid for nid, deg in in_degree.items() if deg == 0])
        levels: list[list[str]] = []
        while current:
            levels.append(current)
            nxt: list[str] = []
            for nid in current:
                for succ in self._adjacency[nid]:
                    in_degree[succ] -= 1
                    if in_degree[succ] == 0:
                        nxt.append(succ)
            current = sorted(nxt)
        return levels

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

    def _compute_skip_set(self, node_ids: set[str]) -> set[str]:
        """top-level 실행을 건너뛸 노드 = 메타-전용 상류 (ADR 0001 2026-05-17 추가).

        메타 노드는 ``_extract_sub_spec``+``run_at``로 조상을 시점마다 재실행하며
        부모 ``results[]``를 읽지 않는다 → 메타는 liveness의 'cut'. 비-메타
        종착점에서 비-메타 노드만 역방향으로 타 LIVE를 구하고(메타에서 멈춤),
        LIVE 아닌 비-메타 노드를 skip. 메타·비-메타 종착점은 항상 실행.
        """
        meta = {
            nid
            for nid in node_ids
            if isinstance(self._instances[nid], MetaNode)
        }
        live: set[str] = set()
        queue: deque[str] = deque()
        # seed: 비-메타 종착점 (그 결과가 곧 파이프라인 출력)
        for nid in node_ids:
            if nid not in meta and not self._adjacency[nid]:
                live.add(nid)
                queue.append(nid)
        # 역전파 — 비-메타 LIVE 노드는 입력을 top-level에서 읽으므로 그
        # 선행 노드도 LIVE. 메타에 도달하면 멈춤(cut): 메타는 부모 결과를
        # 안 읽고 sub-run으로 재실행하므로 liveness를 위로 전파하지 않는다.
        while queue:
            cur = queue.popleft()
            for pred in self._reverse_adjacency[cur]:
                if pred in live:
                    continue
                live.add(pred)
                if pred not in meta:
                    queue.append(pred)
        return {
            nid for nid in node_ids if nid not in meta and nid not in live
        }

    def run(self, context: ExecutionContext | None = None) -> PipelineResult:
        return self.run_with_progress(context=context)

    def run_with_progress(
        self,
        context: ExecutionContext | None = None,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PipelineResult:
        """노드별 started/finished/error 이벤트 emit + 협력적 중단 지원.

        ``progress_callback``은 ``{"type": "started"|"finished"|"error", "node_id": str, ...}``
        형태의 dict를 받는다. None이면 단순 실행.

        ``cancel_event``가 set되면 다음 노드 실행 전 ``PipelineCancelledError``. 메타 노드
        내부 루프(예: Trade(mode=백테스트)의 시점 순회)도 같은 cancel_event를
        ``ExecutionContext``로 전달받아 자체 체크해야 한다.
        """
        if context is None:
            context = ExecutionContext()
        context = context.with_cancel_event(cancel_event)
        # spec.timeframe → 실행 컨텍스트 전파 (ADR 0014 S5) — 노드·엔진이
        # "이 실행이 어떤 봉 단위인가"를 컨텍스트에서 읽는다. 기본 D면 무변.
        if context.timeframe != self.spec.timeframe:
            context = replace(context, timeframe=self.spec.timeframe)
        results: dict[str, pd.DataFrame] = {}

        emit_lock = threading.Lock()

        def emit(event: dict[str, Any]) -> None:
            # 워커 스레드에서 동시 호출 가능 — 콜백 직렬화
            if progress_callback is not None:
                with emit_lock:
                    progress_callback(event)

        for level in self._levels:
            if cancel_event is not None and cancel_event.is_set():
                raise PipelineCancelledError(
                    f"Pipeline cancelled before level {level}"
                )
            # 메타-전용 상류는 top-level 실행 skip (ADR 0001 2026-05-17 추가).
            # FE가 미리보기에 "백테스트 전용 입력" 안내를 띄우도록 skipped
            # 이벤트 발행(started/finished 패턴과 동형 단일 노드 이벤트).
            for n in level:
                if n in self._skip_at_toplevel:
                    emit({"type": "skipped", "node_id": n, "reason": "meta_only"})
            level = [n for n in level if n not in self._skip_at_toplevel]
            # 우회 노드 — 실행 없이 상류를 그대로 하류로 넘긴다. 노드 인스턴스를
            # 아예 호출하지 않으므로 데이터 소스도 건드리지 않는다(이슈 07 계약).
            # 같은 레벨의 나머지 노드보다 먼저 처리해야 하류가 결과를 읽는다
            # (레벨 내부는 상호 비의존이라 순서 자체는 무관하지만 명시적으로).
            for n in level:
                if n in self._bypassed:
                    self._bypass_node(n, results, emit)
            level = [n for n in level if n not in self._bypassed]
            if not level:
                continue
            if len(level) == 1:
                # 단일 노드 레벨(선형 파이프라인)은 인라인 — 기존 동작 보존
                self._execute_node(level[0], results, context, emit)
                continue
            errors: list[tuple[str, Exception]] = []
            with ThreadPoolExecutor(
                max_workers=min(_MAX_WORKERS, len(level))
            ) as ex:
                futures = {
                    ex.submit(
                        self._execute_node, nid, results, context, emit
                    ): nid
                    for nid in level
                }
                for fut in futures:
                    try:
                        fut.result()
                    except Exception as e:  # noqa: BLE001 — 대표 에러 전파용 수집
                        errors.append((futures[fut], e))
            if errors:
                # 위상 순서상 가장 앞선 노드의 에러를 대표로 전파
                errors.sort(
                    key=lambda x: self._topological_order.index(x[0])
                )
                raise errors[0][1]

        terminal_ids = [nid for nid in self._topological_order if not self._adjacency[nid]]
        return PipelineResult(
            node_results={
                nid: _df_to_json_records(df) for nid, df in results.items()
            },
            terminal_node_ids=terminal_ids,
        )

    def _bypass_node(
        self,
        nid: str,
        results: dict[str, pd.DataFrame],
        emit: ProgressCallback,
    ) -> None:
        """우회 노드 pass-through — 단일 상류 결과를 그대로 이 노드의 결과로.

        상태는 기존 ``skipped`` 이벤트를 재사용하되 ``reason``으로 메타-전용
        상류 skip("meta_only")과 구분한다. 상류가 top-level에서 skip된 경우는
        여기 오지 않는다(그 하류도 함께 skip 집합에 든다).

        **상류가 유일하다는 전제**로 ``incoming[0]``만 쓴다 — 우회 허용
        카테고리는 전부 ``max_inputs == 1``이고(``BYPASS_FORBIDDEN_CATEGORIES``
        주석 참조), arity 검증이 bypass 검증보다 먼저 돌아 다입력은 여기 닿기
        전에 걸린다. 그 전제가 깨지면 조용히 첫 상류만 흘리는 대신 터뜨린다.
        """
        incoming = self._reverse_adjacency[nid]
        if len(incoming) > 1:
            raise PipelineValidationError(
                f"우회 노드 {nid}에 상류가 {len(incoming)}개입니다 — 무엇을 "
                "통과시킬지 정의되지 않습니다(우회 허용 카테고리는 단일 입력)."
            )
        if incoming and incoming[0] in results:
            results[nid] = results[incoming[0]]
        emit({"type": "skipped", "node_id": nid, "reason": "bypassed"})

    def _execute_node(
        self,
        nid: str,
        results: dict[str, pd.DataFrame],
        context: ExecutionContext,
        emit: ProgressCallback,
    ) -> None:
        """단일 노드 실행 + started/finished/error/cancelled emit. 같은 레벨에서
        스레드로 동시 호출될 수 있다 (results의 키는 노드별로 달라 경합 없음;
        ancestor 결과는 이전 레벨에서 완료되어 읽기 안전)."""
        node = self._instances[nid]
        emit({"type": "started", "node_id": nid, "node_type": node.type_name})
        # 이 워커 스레드에 진행 sink 바인딩 — DataSource 종목 루프가
        # report_progress로 node_progress 이벤트를 이 노드에 귀속해 발행.
        # cancel_event를 함께 실어 깊은 호출부(report_progress /
        # raise_if_cancelled)가 단일 채널로 협력적 중단된다.
        # prev 복원으로 메타 노드 sub-pipeline 중첩도 안전.
        prev_sink = set_sink(nid, emit, cancel_event=context.cancel_event)
        try:
            if isinstance(node, MetaNode):
                role_sub_specs = self._extract_role_sub_specs(nid)
                sub_runner = SubPipelineRunner(role_sub_specs, context)
                df_out = node.run_meta(sub_runner, context)
            else:
                incoming = self._reverse_adjacency[nid]
                inputs = [results[src_id] for src_id in incoming]
                df_out = node.run(inputs, context)
        except PipelineCancelledError:
            emit({"type": "cancelled", "node_id": nid})
            raise
        except NodeContractError as e:
            err = NodeContractError(
                type_name=e.type_name, message=e.message, node_id=nid
            )
            emit({"type": "error", "node_id": nid, "message": str(err)})
            raise err from e
        except Exception as e:
            err = NodeExecutionError(
                node_id=nid, node_type=node.type_name, cause=e
            )
            emit({"type": "error", "node_id": nid, "message": str(err)})
            raise err from e
        finally:
            restore_sink(prev_sink)

        results[nid] = df_out
        emit(
            {
                "type": "finished",
                "node_id": nid,
                # 실행 중에도 완료 노드 결과를 미리 볼 수 있도록 rows 동봉
                # (최종 done의 node_results와 동일 형식). WS 직렬화는 api의
                # date-safe 인코더가 처리.
                "rows": _df_to_json_records(df_out),
            }
        )

    def _extract_role_sub_specs(
        self, meta_node_id: str
    ) -> dict[str, PipelineSpec]:
        """메타노드 진입 엣지를 ``target_port`` 역할별로 묶어 각 역할의
        sub-PipelineSpec(직접 입력 노드 + ancestor 폐포 + 그 사이 edge)을 만든다.

        ``target_port`` None은 발굴 역할 (ADR 0008 슬라이스 1). 발굴만 있는
        그래프는 발굴 한 역할에 메타의 전체 ancestor가 담겨 기존 단일-발굴
        동작과 동등하다(후방호환).
        """
        role_seeds: dict[str, list[str]] = {}
        for e in self.spec.edges:
            if e.target == meta_node_id:
                role = e.target_port or "발굴"
                role_seeds.setdefault(role, []).append(e.source)

        sub_specs: dict[str, PipelineSpec] = {}
        for role, seeds in role_seeds.items():
            ancestors: set[str] = set()
            stack = list(seeds)
            while stack:
                nid = stack.pop()
                if nid in ancestors:
                    continue
                ancestors.add(nid)
                stack.extend(self._reverse_adjacency[nid])
            sub_nodes = [n for n in self.spec.nodes if n.id in ancestors]
            sub_edges = [
                e
                for e in self.spec.edges
                if e.source in ancestors and e.target in ancestors
            ]
            # 부모 timeframe 상속 — 안 하면 intraday 전용 노드가 담긴 sub-spec이
            # 기본값 "D"로 만들어져 서브 검증(규칙 2)에서 깨진다 (ADR 0014 S5).
            sub_specs[role] = PipelineSpec(
                nodes=sub_nodes, edges=sub_edges, timeframe=self.spec.timeframe
            )
        return sub_specs


class SubPipelineRunner:
    """메타 노드에 전달되는 역할별 sub-pipeline 재실행기 (ADR 0008 슬라이스 1).

    메타 노드가 ``run_role_at(role, reference_time)``을 호출하면 그 역할의
    sub-pipeline이 해당 시점으로 실행되어 ``PipelineResult``를 반환. 같은
    ``base_context.data_source`` 인스턴스를 공유해 인메모리/디스크 캐시가
    시점·역할 간 hit 가능. ``run_at``은 발굴 역할 별칭(단일-발굴 후방호환).
    """

    def __init__(
        self,
        role_sub_specs: dict[str, PipelineSpec],
        base_context: ExecutionContext,
    ) -> None:
        self._role_sub_specs = role_sub_specs
        self._base_context = base_context

    def has_role(self, role: str) -> bool:
        """역할 sub-pipeline이 배선됐는지. 엔진이 빈통과(미배선) 분기에 쓴다
        (예: 타점 역할 없으면 watchlist 전부 타점 통과)."""
        sub_spec = self._role_sub_specs.get(role)
        return sub_spec is not None and bool(sub_spec.nodes)

    def run_role_at(
        self,
        role: str,
        reference_time: date,
        *,
        watchlist: tuple[dict, ...] | None = None,
        positions: tuple[dict, ...] | None = None,
        reference_ts: datetime | None = None,
    ) -> PipelineResult:
        """역할 sub-pipeline을 시점 ``reference_time``으로 실행. 엔진이 현재
        watchlist/positions를 넘기면 ExecutionContext로 주입돼 Watchlist/
        PositionsSourceNode가 방출한다 (ADR 0008 슬라이스 2).

        ``reference_ts``: intraday 실행의 기준 **봉 종료 시각** (ADR 0014 S5) —
        엔진이 봉 스텝마다 넘긴다. None(기본) = 일봉 실행 그대로."""
        sub_spec = self._role_sub_specs.get(role)
        if sub_spec is None or not sub_spec.nodes:
            return PipelineResult(node_results={}, terminal_node_ids=[])
        # base_context를 replace — data_source/trade_client/ledger/disclosure_source/
        # issue_judge 등 모든 주입 채널을 자동 보존(화이트리스트 누락 방지, ADR 0009).
        # 역할별로 reference_time(+ts)·watchlist·positions만 덮어쓴다.
        ctx = replace(
            self._base_context,
            reference_time=reference_time,
            reference_ts=reference_ts,
            watchlist=tuple(watchlist) if watchlist is not None else None,
            positions=tuple(positions) if positions is not None else None,
        )
        return Pipeline(sub_spec).run(ctx)

    def run_at(self, reference_time: date) -> PipelineResult:
        """발굴 역할 실행 — 단일-발굴 메타노드 후방호환 별칭."""
        return self.run_role_at("발굴", reference_time)
