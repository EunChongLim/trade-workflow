"""테스트 격리: 매 테스트마다 글로벌 레지스트리를 비움."""

import pytest

from swing_trader.nodes.registry import clear_registry


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_registry()
    yield
    clear_registry()
