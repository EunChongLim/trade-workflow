"""timeframe 계약 + 정직 가드 (ADR 0013).

살아있는 제품 결함의 제거가 목적이다: 일봉 노드 조합에 "초단타" 라벨을 붙여
저장해도 시스템 어디에서도 거부하지 않았다 — interval≥1(영업일), date 타입,
15:40 cron 전부가 조용히 일봉으로 해석할 뿐이었다. 이 파일이 고정하는 계약:

  1. 하위호환 — ``timeframe`` 필드 없는 옛 스펙은 "D"(일봉)로 해석된다.
  2. 미지원 timeframe 거부 — 스키마는 선언하되(확장 여지) 런타임 미지원이면
     Pipeline 검증이 **다음 행동이 담긴** 에러로 거부한다(에러 텍스트 = AI
     self-heal 입력).
  3. 노드 시간축 계약 — 각 노드는 ``supported_timeframes``를 선언하고, 스펙
     timeframe을 지원하지 않는 노드는 위반 목록에 잡힌다.
  4. 타점 포트 계약 — intraday 스펙은 타점 역할에 intraday-capable 노드가
     최소 1개 있어야 한다(일봉 노드만으로 "초단타"를 흉내내는 것의 차단).
  5. 라벨 정직성 — 초단타류 키워드 이름 + timeframe="D"는 소프트 경고.
"""

from __future__ import annotations

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, FilterNode, ParamsBase
from swing_trader.nodes.errors import PipelineValidationError
from swing_trader.nodes.pipeline import (
    SUPPORTED_TIMEFRAMES,
    Pipeline,
    PipelineSpec,
    format_timeframe_violations,
    timeframe_label_warning,
    timeframe_violations,
)
from swing_trader.nodes.registry import list_nodes, register_node

from ._dummies import ALL_DUMMIES


class DummyIntradayFilter(FilterNode):
    """분봉을 이해하는 더미 — 타점 포트 계약(규칙 3) 검증용.

    S4: 타점 자격 = supported만으론 부족하고 **실행 봉 데이터**를 읽어야 한다
    (data_timeframe="execution") — 일봉 게이트가 15m을 '허용'만 해도 타점을
    자처하면 일봉으로 초단타 흉내가 되살아난다.
    """

    type_name = "dummy_intraday_filter"
    display_name = "Dummy Intraday Filter"
    Params = ParamsBase
    supported_timeframes = frozenset({"D", "15m"})
    data_timeframe = "execution"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        return df


class DummyDailyGate(FilterNode):
    """일봉 데이터 고정(D-native)이지만 15m 스펙 *존재*는 허용되는 더미 —
    시황 게이트류. 타점 자격은 없다."""

    type_name = "dummy_daily_gate"
    display_name = "Dummy Daily Gate"
    Params = ParamsBase
    supported_timeframes = frozenset({"D", "15m"})
    data_timeframe = "D"

    def _filter(self, df: pd.DataFrame, context: ExecutionContext) -> pd.DataFrame:
        return df


@pytest.fixture
def registered():
    for cls in ALL_DUMMIES:
        register_node(cls)
    register_node(DummyIntradayFilter)
    register_node(DummyDailyGate)


def _spec(timeframe: str | None = None, **kwargs) -> PipelineSpec:
    payload: dict = {
        "nodes": [{"id": "s1", "type": "dummy_source", "params": {}}],
        "edges": [],
        **kwargs,
    }
    if timeframe is not None:
        payload["timeframe"] = timeframe
    return PipelineSpec.model_validate(payload)


# ── 계약 1: 하위호환 ────────────────────────────────────────────────────────


def test_spec_without_timeframe_defaults_to_daily(registered):
    spec = _spec()
    assert spec.timeframe == "D"
    Pipeline(spec)  # 기존 스펙은 검증도 그대로 통과


def test_invalid_timeframe_string_rejected_by_schema():
    with pytest.raises(Exception):  # pydantic ValidationError
        _spec(timeframe="3m")


# ── 계약 2: 미지원 timeframe 거부 + 안내 문구 ───────────────────────────────


def test_supported_timeframes_are_daily_and_15m():
    # S5(2026-08-25)에서 "15m" 개방 — 데이터·엔진·어휘·배선이 갖춰진 뒤에야
    # 열렸다. 다음 확대(5/30/60m)도 같은 규율: 검증 없이 이 집합만 넓히지 말 것.
    assert SUPPORTED_TIMEFRAMES == frozenset({"D", "15m"})


def test_unsupported_timeframe_rejected_with_next_action(registered):
    with pytest.raises(PipelineValidationError) as e:
        Pipeline(_spec(timeframe="5m"))
    msg = str(e.value)
    assert "5m" in msg
    assert "지원" in msg  # 무엇이 문제인지
    assert "D(일봉)" in msg  # 현재 지원 범위
    assert "create_dev_issue" in msg  # 다음 행동 (AI self-heal 입력)


def test_unsupported_timeframe_violation_kind(registered):
    v = timeframe_violations(_spec(timeframe="5m"))
    assert len(v) == 1
    assert v[0].kind == "unsupported_timeframe"


# ── 계약 3: 노드 supported_timeframes ───────────────────────────────────────


def test_node_lacking_timeframe_support_is_listed(registered):
    # supported를 넓혀 규칙 1을 통과시키고 규칙 2를 단독 검증한다 —
    # S5에서 SUPPORTED_TIMEFRAMES가 넓어지는 순간의 동작을 미리 고정.
    spec = _spec(timeframe="15m")
    v = timeframe_violations(spec, supported=frozenset({"D", "15m"}))
    kinds = {x.kind for x in v}
    assert "node_timeframe" in kinds
    node_violations = [x for x in v if x.kind == "node_timeframe"]
    assert node_violations[0].node_id == "s1"
    assert node_violations[0].node_type == "dummy_source"


def test_intraday_capable_node_passes_node_rule(registered):
    spec = PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "s1", "type": "dummy_source", "params": {}},
                {"id": "f1", "type": "dummy_intraday_filter", "params": {}},
            ],
            "edges": [{"source": "s1", "target": "f1"}],
            "timeframe": "15m",
        }
    )
    v = timeframe_violations(spec, supported=frozenset({"D", "15m"}))
    # dummy_source(일봉 전용)만 걸리고 intraday filter는 통과
    assert all(x.node_id != "f1" for x in v)
    assert any(x.node_id == "s1" for x in v)


def test_unknown_node_type_skipped_by_timeframe_rules(registered):
    # 미등록 타입은 기존 "Unknown node type" 검증의 몫 — 에러 사유를 뺏지 않는다
    # (forbidden_bypass_nodes와 같은 규약).
    spec = PipelineSpec.model_validate(
        {
            "nodes": [{"id": "x", "type": "no_such_type", "params": {}}],
            "edges": [],
            "timeframe": "15m",
        }
    )
    v = timeframe_violations(spec, supported=frozenset({"D", "15m"}))
    assert all(x.kind != "node_timeframe" for x in v)


# ── 계약 4: intraday 스펙의 타점 포트 ───────────────────────────────────────


def _meta_spec(timing_node_type: str | None) -> PipelineSpec:
    nodes = [
        {"id": "s1", "type": "dummy_intraday_filter", "params": {}},  # 발굴 대용
        {"id": "src", "type": "dummy_source", "params": {}},
        {"id": "m", "type": "dummy_meta", "params": {}},
    ]
    edges = [
        {"source": "src", "target": "s1"},
        {"source": "s1", "target": "m"},  # target_port 없음 = 발굴
    ]
    if timing_node_type is not None:
        nodes.append({"id": "t1", "type": timing_node_type, "params": {}})
        edges.append({"source": "t1", "target": "m", "target_port": "타점"})
    return PipelineSpec.model_validate(
        {"nodes": nodes, "edges": edges, "timeframe": "15m"}
    )


def test_intraday_spec_requires_intraday_capable_timing_port(registered):
    v = timeframe_violations(
        _meta_spec(timing_node_type=None), supported=frozenset({"D", "15m"})
    )
    assert any(x.kind == "timing_port" for x in v)


def test_intraday_timing_port_with_capable_node_passes(registered):
    v = timeframe_violations(
        _meta_spec(timing_node_type="dummy_intraday_filter"),
        supported=frozenset({"D", "15m"}),
    )
    assert all(x.kind != "timing_port" for x in v)


def test_daily_gate_node_does_not_qualify_as_timing(registered):
    # S4: 일봉 게이트(supported에 15m 포함, data_timeframe="D")가 타점 포트에
    # 있어도 자격 미달 — 일봉 데이터로는 하루 안의 매수 시점을 못 판정한다.
    v = timeframe_violations(
        _meta_spec(timing_node_type="dummy_daily_gate"),
        supported=frozenset({"D", "15m"}),
    )
    assert any(x.kind == "timing_port" for x in v)


def test_intraday_spec_rejects_execution_node_downstream_of_all_market(registered):
    # 전시장 소스 하류의 실행-봉 노드 = 전시장 × 분봉 스캔 (콜 볼륨상 물리
    # 불가, ADR 0014). 스펙 검증이 구조적으로 거부한다.
    spec = PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "mkt", "type": "dummy_source", "params": {}},
                {"id": "f", "type": "dummy_intraday_filter", "params": {}},
            ],
            "edges": [{"source": "mkt", "target": "f"}],
            "timeframe": "15m",
        }
    )
    # dummy_source를 전시장 소스로 취급하도록 마킹된 타입 목록 사용
    v = timeframe_violations(
        spec,
        supported=frozenset({"D", "15m"}),
        full_market_types=frozenset({"dummy_source"}),
    )
    assert any(x.kind == "full_market_intraday" for x in v)


def test_all_market_upstream_of_daily_gate_is_fine_in_intraday(registered):
    # 전시장 발굴(일봉 게이트) 자체는 정당 — EOD 1회 일봉 스캔은 기존 비용.
    spec = PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "mkt", "type": "dummy_source", "params": {}},
                {"id": "g", "type": "dummy_daily_gate", "params": {}},
            ],
            "edges": [{"source": "mkt", "target": "g"}],
            "timeframe": "15m",
        }
    )
    v = timeframe_violations(
        spec,
        supported=frozenset({"D", "15m"}),
        full_market_types=frozenset({"dummy_source"}),
    )
    assert all(x.kind != "full_market_intraday" for x in v)


def test_daily_spec_never_checks_timing_port(registered):
    # 기존 일봉 스펙(4역할 미배선 포함)은 규칙 4의 대상이 아니다 — 하위호환.
    spec = PipelineSpec.model_validate(
        {
            "nodes": [
                {"id": "src", "type": "dummy_source", "params": {}},
                {"id": "m", "type": "dummy_meta", "params": {}},
            ],
            "edges": [{"source": "src", "target": "m"}],
        }
    )
    assert timeframe_violations(spec) == []


def test_format_violations_mentions_each_rule(registered):
    v = timeframe_violations(
        _meta_spec(timing_node_type=None), supported=frozenset({"D", "15m"})
    )
    msg = format_timeframe_violations(v)
    assert "타점" in msg
    assert "dummy_source" in msg  # node_timeframe 위반 노드가 문구에 등장


# ── 계약 5: 라벨 정직성 (소프트 경고) ───────────────────────────────────────


def test_intraday_label_on_daily_spec_warns(registered):
    spec = _spec()  # timeframe="D"
    w = timeframe_label_warning(spec, "초단타-실험", None)
    assert w is not None
    assert "일봉" in w  # "이 스펙은 일봉으로 실행된다"는 사실 고지


def test_intraday_label_warning_covers_keywords(registered):
    spec = _spec()
    for text in ("스캘핑 v1", "데이트레이딩", "분봉 타점", "단타법"):
        assert timeframe_label_warning(spec, text) is not None, text


def test_plain_label_no_warning(registered):
    spec = _spec()
    assert timeframe_label_warning(spec, "전황식-눌림", "손절 5% 변형") is None


def test_no_warning_when_no_texts(registered):
    assert timeframe_label_warning(_spec(), None) is None


# ── 노드 카탈로그 노출 ──────────────────────────────────────────────────────


def test_list_nodes_exposes_timeframes(registered):
    catalog = list_nodes()
    assert catalog, "레지스트리가 비어 있으면 안 됨"
    for entry in catalog:
        assert entry["timeframes"], entry["type"]
    by_type = {e["type"]: e for e in catalog}
    assert by_type["dummy_source"]["timeframes"] == ["D"]
    assert by_type["dummy_intraday_filter"]["timeframes"] == ["15m", "D"]
