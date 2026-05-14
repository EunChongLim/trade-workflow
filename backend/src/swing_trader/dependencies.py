"""FastAPI Depends 함수들 — 테스트에서 app.dependency_overrides로 mock."""

from fastapi import Request

from .data_sources import DataSource


def get_data_source(request: Request) -> DataSource:
    """앱 lifespan이 ``app.state.data_source``에 세팅한 단일 인스턴스를 반환."""
    return request.app.state.data_source
