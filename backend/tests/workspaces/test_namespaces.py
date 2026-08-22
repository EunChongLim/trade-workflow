"""네임스페이스 화이트리스트는 단일 원천이어야 한다.

두 곳에 따로 선언돼 있던 시절, 한쪽만 고치면 AI는 저장에 성공하는데
화면은 404를 받는 어긋남이 생겼다. 이 테스트가 그 재발을 막는다.
"""

import pytest

from swing_trader.api.workspaces import ALLOWED_NAMESPACES as API_NS
from swing_trader.chat.wskey import ALLOWED_NAMESPACES as CHAT_NS
from swing_trader.chat.wskey import validate_workspace
from swing_trader.workspaces import ALLOWED_NAMESPACES


def test_ai_namespace_is_allowed():
    assert "ai" in ALLOWED_NAMESPACES


def test_all_consumers_share_one_source():
    # 값 비교가 아니라 **같은 객체**여야 한다 — 값만 같으면 한쪽이 조용히 갈린다.
    assert API_NS is ALLOWED_NAMESPACES
    assert CHAT_NS is ALLOWED_NAMESPACES


def test_validate_workspace_accepts_ai_key():
    validate_workspace("ai/experiment-1")  # raise 없으면 통과


def test_validate_workspace_still_rejects_unknown_namespace():
    with pytest.raises(ValueError):
        validate_workspace("evil/foo")
