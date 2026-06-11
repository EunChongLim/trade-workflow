"""API 테스트 격리.

매 테스트마다 노드 레지스트리를 비우고, FastAPI 앱의 TestClient를 생성한다.
lifespan에서 register_all_nodes()가 다시 호출되어 라이브러리가 등록된다.
"""

import pytest
from fastapi.testclient import TestClient

from swing_trader.main import app
from swing_trader.nodes.registry import clear_registry
from swing_trader.run_history import RunHistory


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()


@pytest.fixture
def client():
    # TestClient의 context manager가 lifespan을 트리거 → startup에서 register_all_nodes
    with TestClient(app) as c:
        # lifespan의 RunHistory(path=.cache/run_history.jsonl)를 인메모리로 격리 —
        # 성공 실행 테스트가 실 파일(AI 패널 데이터원)에 기록을 남기지 않도록.
        # 주의: lifespan의 ChatToolService는 기동 시점의 실 RunHistory를 캡처 — 이 swap 후
        # 둘은 다른 인스턴스다(채팅 도구 경유 런 조회 통합 테스트를 여기 쓰지 말 것). 또한
        # lifespan의 _load_and_compact가 실 파일을 rewrite하므로 무접촉 보장은 아님(append만 차단).
        c.app.state.run_history = RunHistory()
        yield c
