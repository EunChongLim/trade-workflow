"""diff 경계 검사기 — 빌더 에이전트의 변경을 머지 전에 기계적으로 판정한다.

에이전트의 자제력(프롬프트 규약)을 믿지 않는다 — 허용 목록 밖의 변경이
하나라도 있으면 그 빌드는 머지되지 않는다(재시도 → 백로그 전환). 이 경계
덕에 "대화 한 번으로 검증된 전략의 코드가 바뀌는" 사고가 구조적으로
불가능하다 (스펙 §3.3).

패턴 매칭이 아니라 명시 prefix 비교를 쓴다 — 허용 범위가 곧 보안 경계라
읽는 사람이 규칙을 오해 없이 감사할 수 있어야 한다.
"""

from __future__ import annotations

# (status, repo 상대 경로) — status는 git name-status 규약의 머리글자:
# A(추가)·M(수정)·D(삭제)·R(개명). worktree.changed_files()가 이 규약으로 준다.
FileChange = tuple[str, str]

# 신규 파일(A)을 허용하는 디렉토리 — 새 노드·새 테스트·새 데이터 어댑터·백로그.
_ADD_PREFIXES = (
    "backend/src/swing_trader/nodes/library/",
    "backend/tests/",
    "backend/src/swing_trader/data_sources/",
    ".scratch/",
)

# 수정(M)을 허용하는 자리 — 등록/export 파일과 테스트·백로그만.
# 기존 노드·엔진·설정 수정은 여기 없으므로 전부 위반이 된다.
_MODIFY_EXACT = (
    "backend/src/swing_trader/nodes/library/__init__.py",
    "backend/src/swing_trader/data_sources/__init__.py",
)
_MODIFY_PREFIXES = (
    "backend/tests/",
    ".scratch/",
)

# 삭제(D)·개명(R)은 백로그 정리 외 전부 금지 — 빌드는 "추가"이지 "정리"가 아니다.
_DELETE_PREFIXES = (".scratch/",)


def _norm(path: str) -> str:
    return path.replace("\\", "/")


def check_boundary(changes: list[FileChange]) -> list[str]:
    """허용 목록 밖 변경의 위반 메시지 리스트를 반환한다. 빈 리스트 = 통과."""
    violations: list[str] = []
    for status, raw in changes:
        path = _norm(raw)
        if status == "A":
            if not path.startswith(_ADD_PREFIXES):
                violations.append(
                    f"신규 파일 {path!r}은 허용 디렉토리 밖이다 "
                    f"(허용: {', '.join(_ADD_PREFIXES)})"
                )
        elif status == "M":
            if path not in _MODIFY_EXACT and not path.startswith(_MODIFY_PREFIXES):
                violations.append(
                    f"기존 파일 {path!r} 수정은 금지다 — 수정은 등록 파일"
                    f"({', '.join(_MODIFY_EXACT)})과 테스트·백로그만 허용"
                )
        elif status in ("D", "R"):
            if not path.startswith(_DELETE_PREFIXES):
                verb = "삭제" if status == "D" else "개명"
                violations.append(f"{path!r} {verb}은 금지다 — 빌드는 추가만 한다")
        else:
            violations.append(f"알 수 없는 변경 상태 {status!r}: {path!r} — 보수적으로 거부")
    return violations
