class PipelineValidationError(Exception):
    """그래프 검증 단계에서 발생하는 에러. API는 400으로 매핑."""


class NodeExecutionError(Exception):
    """노드 run() 실행 중 발생한 에러. API는 500으로 매핑."""

    def __init__(self, node_id: str, node_type: str, cause: Exception):
        self.node_id = node_id
        self.node_type = node_type
        self.cause = cause
        super().__init__(f"Node {node_id} ({node_type}) failed: {cause}")


class NodeContractError(Exception):
    """노드 카테고리 invariant 위반. API는 500으로 매핑.

    베이스에서 raise할 땐 node_id 미상이라 None. Pipeline.run이 catch 후
    node_id를 보강한 새 인스턴스로 re-raise한다 (immutable).
    """

    def __init__(self, type_name: str, message: str, node_id: str | None = None):
        self.type_name = type_name
        self.message = message
        self.node_id = node_id
        prefix = f"Node {node_id} ({type_name})" if node_id else f"Node {type_name}"
        super().__init__(f"{prefix} contract violated: {message}")


class PipelineCancelledError(Exception):
    """``cancel_event`` set으로 인한 협력적 중단. API는 200 ``cancelled`` 응답."""
