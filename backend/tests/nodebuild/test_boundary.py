"""diff 경계 검사기 — 허용 경로 밖 변경을 기계적으로 잡는다 (스펙 §3.3).

빌더 에이전트의 자제력을 믿지 않는다 — 머지 전 diff 전체가 이 검사를
통과해야 한다. 위반은 경로가 담긴 메시지 리스트로 나온다(빈 리스트=통과).
"""

from swing_trader.nodebuild.boundary import check_boundary


def test_new_node_with_test_and_registration_passes():
    assert check_boundary([
        ("A", "backend/src/swing_trader/nodes/library/news_score.py"),
        ("A", "backend/tests/nodes/library/test_news_score.py"),
        ("M", "backend/src/swing_trader/nodes/library/__init__.py"),
    ]) == []


def test_new_data_adapter_passes():
    assert check_boundary([
        ("A", "backend/src/swing_trader/data_sources/naver_news.py"),
        ("A", "backend/tests/data_sources/test_naver_news.py"),
        ("M", "backend/src/swing_trader/data_sources/__init__.py"),
    ]) == []


def test_engine_modification_rejected():
    violations = check_boundary(
        [("M", "backend/src/swing_trader/nodes/rule_engine.py")]
    )
    assert len(violations) == 1
    assert "rule_engine.py" in violations[0]


def test_existing_node_modification_rejected():
    assert check_boundary(
        [("M", "backend/src/swing_trader/nodes/library/filters.py")]
    )


def test_frontend_and_config_rejected():
    assert check_boundary([("A", "frontend/src/Evil.tsx")])
    assert check_boundary([("M", "backend/src/swing_trader/settings.py")])
    assert check_boundary([("A", ".env")])


def test_deletion_rejected_everywhere_but_scratch():
    assert check_boundary(
        [("D", "backend/src/swing_trader/nodes/library/filters.py")]
    )
    assert check_boundary([("D", ".scratch/ai-panel-backlog/issues/03-x.md")]) == []


def test_rename_rejected():
    assert check_boundary(
        [("R", "backend/src/swing_trader/nodes/library/filters.py")]
    )


def test_scratch_issue_update_passes():
    assert check_boundary([
        ("M", ".scratch/ai-panel-backlog/issues/03-news.md"),
        ("A", ".scratch/ai-panel-backlog/issues/04-followup.md"),
    ]) == []


def test_test_modification_allowed():
    # 기존 테스트 수정 허용 — conftest 픽스처 추가 등이 새 노드 테스트에 필요할 수 있다.
    assert check_boundary([("M", "backend/tests/nodes/conftest.py")]) == []


def test_backslash_paths_normalized():
    assert check_boundary([
        ("A", "backend\\src\\swing_trader\\nodes\\library\\news_score.py"),
    ]) == []


def test_multiple_violations_all_reported():
    violations = check_boundary([
        ("M", "backend/src/swing_trader/nodes/pipeline.py"),
        ("A", "backend/src/swing_trader/nodes/library/ok_node.py"),
        ("D", "docs/adr/0001-x.md"),
    ])
    assert len(violations) == 2
