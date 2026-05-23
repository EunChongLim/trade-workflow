"""테스트 수집 루트 — `integration` 마커는 명시 `-m integration` 시에만 실행."""

from __future__ import annotations


def pytest_collection_modifyitems(config, items):
    """`integration` 마커 테스트를 일반 `pytest` 호출에서 deselect.

    사용자가 `-m`을 명시한 경우(예: `pytest -m integration` 또는 `-m 'not foo'`)에는
    그 의도를 존중하고 자동 deselect를 적용하지 않는다.
    """
    if config.option.markexpr:
        return

    deselected = []
    remaining = []
    for item in items:
        if item.get_closest_marker("integration"):
            deselected.append(item)
        else:
            remaining.append(item)
    if deselected:
        items[:] = remaining
        config.hook.pytest_deselected(items=deselected)
