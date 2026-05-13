class PipelineValidationError(Exception):
    """그래프 검증 단계에서 발생하는 에러. API는 400으로 매핑."""


class NodeExecutionError(Exception):
    """노드 run() 실행 중 발생한 에러. API는 500으로 매핑."""

    def __init__(self, node_id: str, node_type: str, cause: Exception):
        self.node_id = node_id
        self.node_type = node_type
        self.cause = cause
        super().__init__(f"Node {node_id} ({node_type}) failed: {cause}")
