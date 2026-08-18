"""API 테스트 격리.

매 테스트마다 노드 레지스트리를 비우고, FastAPI 앱의 TestClient를 생성한다.
lifespan에서 register_all_nodes()가 다시 호출되어 라이브러리가 등록된다.

이슈 14 이후: 워크스페이스·실행 이력·AI 대화·스냅샷은 **사용자별**이고, 루트
conftest의 autouse 픽스처가 그 레지스트리를 tmp 뿌리로 옮겨 둔다. 그래서 예전에
여기 있던 "실 `.cache/run_history.jsonl`에 append하지 않도록 인메모리로 교체"
꼼수는 필요 없어졌다 — 실 파일에 닿을 경로 자체가 없다. 저장소를 갈아 끼워야
하는 테스트는 루트 conftest의 ``stores`` 픽스처를 쓴다.

루프 3 차단 이슈 A 이후: lifespan이 조립하는 **전역** 자원(설정·원장·KIS 캐시)의
뿌리도 루트 conftest가 ``SWING_TRADER_CACHE_DIR``로 tmp에 옮겨 둔다. 그리고
무인 자동매매 스케줄러는 명시 옵트인이라 **여기서 뜨지 않는다** —
``tests/test_scheduler_optin.py``가 그 계약을 못 박는다.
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
