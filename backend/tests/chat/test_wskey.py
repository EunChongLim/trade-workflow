"""캔버스 키 — 'user/foo'·'claude/bar'·'draft' 검증/파일 키 인코딩 (스펙 §0 원칙)."""
import pytest

from swing_trader.chat.wskey import dir_key, validate_workspace


def test_dir_key_encodes_slash():
    assert dir_key("user/my-strategy") == "user__my-strategy"
    assert dir_key("claude/idea_1") == "claude__idea_1"
    assert dir_key("draft") == "draft"


@pytest.mark.parametrize("ok", ["draft", "user/abc", "claude/a-b_1"])
def test_validate_accepts_valid_keys(ok):
    validate_workspace(ok)  # no raise


@pytest.mark.parametrize("bad", ["", "etc/x", "user/", "user/../evil", "user/a b", "user"])
def test_validate_rejects_invalid_keys(bad):
    with pytest.raises(ValueError):
        validate_workspace(bad)
