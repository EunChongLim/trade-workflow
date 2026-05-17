"""FastAPI Depends 함수들 — 테스트에서 app.dependency_overrides로 mock."""

from fastapi import Request

from .data_sources import DataSource
from .settings import SettingsStore


def get_data_source(request: Request) -> DataSource:
    """앱 lifespan이 ``app.state.data_source``에 세팅한 단일 인스턴스를 반환."""
    return request.app.state.data_source


def get_settings(request: Request) -> SettingsStore:
    """lifespan이 ``app.state.settings``에 세팅한 단일 저장소를 반환."""
    return request.app.state.settings


def get_kis_client(request: Request):
    """lifespan이 ``app.state.kis_client``에 세팅한 공유 KisClient를 반환.

    설정 PUT이 동시 in-flight 캡을 라이브 적용할 대상 (ADR 0004 "추가").
    """
    return request.app.state.kis_client
