"""FastAPI exception handlers — 도메인 예외를 HTTP 상태 코드로 매핑."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..data_sources import DataSourceError
from ..nodes.errors import (
    NodeContractError,
    NodeExecutionError,
    PipelineValidationError,
)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(PipelineValidationError)
    async def _validation(_: Request, exc: PipelineValidationError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(NodeContractError)
    async def _contract(_: Request, exc: NodeContractError):
        return JSONResponse(
            status_code=500,
            content={
                "detail": str(exc),
                "node_id": exc.node_id,
                "node_type": exc.type_name,
            },
        )

    @app.exception_handler(NodeExecutionError)
    async def _exec(_: Request, exc: NodeExecutionError):
        # 노드가 외부 데이터 소스 호출 중 실패한 경우는 502로 분리
        if isinstance(exc.cause, DataSourceError):
            return JSONResponse(
                status_code=502,
                content={
                    "detail": str(exc.cause),
                    "node_id": exc.node_id,
                    "node_type": exc.node_type,
                },
            )
        return JSONResponse(
            status_code=500,
            content={
                "detail": str(exc),
                "node_id": exc.node_id,
                "node_type": exc.node_type,
            },
        )
