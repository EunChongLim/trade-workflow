"""nodes 패키지의 공개 API가 한 import 경로로 노출되는지 검증."""


def test_public_api_imports():
    from swing_trader.nodes import (
        CombineNode,
        EdgeSpec,
        ExecutionContext,
        FilterNode,
        MetaNode,
        Node,
        NodeCategory,
        NodeContractError,
        NodeExecutionError,
        NodeSpec,
        OutputNode,
        ParamsBase,
        Pipeline,
        PipelineResult,
        PipelineSpec,
        PipelineValidationError,
        RegularNode,
        ScoreNode,
        SourceNode,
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
    assert issubclass(NodeContractError, Exception)
    assert hasattr(ParamsBase, "model_config")
    assert hasattr(NodeSpec, "model_fields")
    assert hasattr(EdgeSpec, "model_fields")
    assert hasattr(PipelineSpec, "model_fields")
    assert hasattr(PipelineResult, "model_fields")

    # 카테고리 베이스 관계
    assert issubclass(RegularNode, Node)
    assert issubclass(MetaNode, Node)
    assert issubclass(SourceNode, RegularNode)
    assert issubclass(FilterNode, RegularNode)
    assert issubclass(ScoreNode, RegularNode)
    assert issubclass(CombineNode, RegularNode)
    assert issubclass(OutputNode, RegularNode)

    # ExecutionContext는 dataclass — 기본 인스턴스화 가능
    assert ExecutionContext().data_source is None
