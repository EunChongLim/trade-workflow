from swing_trader.chat.system_prompt import build_system_prompt


def test_prompt_contains_core_rules():
    p = build_system_prompt()
    for required in [
        "발굴", "타점", "퇴출", "청산",          # 4역할 용어
        "초보",                                    # 사용자 배려
        "백테스트",                                 # 실행은 사용자 몫
        "create_dev_issue", "write_workspace",    # 도구 수칙
        "in_sample_repeat",                        # 과최적화 경고 — agent.py 도구
        "timeframe", "일봉", "초단타",              # 시간축 정직 규범 (ADR 0013) —
        # "일봉 조합을 초단타로 라벨링해 저장하지 마라"가 프롬프트에서 빠지면
        # 가드의 마지막 겹(모델 규범)이 조용히 사라진다.
        # 설명에서 이미 한 번 지워진 적 있다(마스터 대비). 이 목록에서 또
        # 빠지면 초록불인 채로 조용히 두 번째로 지워질 수 있다(리뷰 Important 3).
    ]:
        assert required in p, f"시스템 프롬프트에 '{required}'가 없음"


def test_prompt_is_static():
    assert build_system_prompt() == build_system_prompt()  # 캐시 친화 — 동적 값 금지
