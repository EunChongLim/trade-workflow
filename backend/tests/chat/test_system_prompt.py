from swing_trader.chat.system_prompt import build_system_prompt


def test_prompt_contains_core_rules():
    p = build_system_prompt()
    for required in [
        "발굴", "타점", "퇴출", "청산",          # 4역할 용어
        "초보",                                    # 사용자 배려
        "백테스트",                                 # 실행은 사용자 몫
        "create_dev_issue", "write_workspace",    # 도구 수칙
    ]:
        assert required in p, f"시스템 프롬프트에 '{required}'가 없음"


def test_prompt_is_static():
    assert build_system_prompt() == build_system_prompt()  # 캐시 친화 — 동적 값 금지
