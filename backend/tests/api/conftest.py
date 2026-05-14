"""API 테스트 격리.

매 테스트마다 노드 레지스트리를 비우고, FastAPI 앱의 TestClient를 생성한다.
lifespan에서 register_all_nodes()가 다시 호출되어 라이브러리가 등록된다.
"""

import pytest
from fastapi.testclient import TestClient

from swing_trader.main import app
from swing_trader.nodes.registry import clear_registry


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()


@pytest.fixture
def client():
    # TestClient의 context manager가 lifespan을 트리거 → startup에서 register_all_nodes
    with TestClient(app) as c:
        yield c
