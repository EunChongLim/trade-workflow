"""게이트 러너 — worktree에서 저장소 게이트(pytest·ruff)를 돌린다 (스펙 §3.2).

빌더 에이전트가 "그린 확인했다"고 말해도 믿지 않는다 — 머지 판정은 서버가
직접 돌린 게이트 결과만 쓴다. 첫 실패에서 중단해 실패 출력 꼬리를 재시도
프롬프트(retry_context)에 넘긴다.

게이트는 서버와 같은 venv의 python으로 돈다(sys.executable) — worktree에
별도 환경을 만들지 않는다: 빌더가 새 의존성을 추가하는 것은 경계 위반
(pyproject.toml 수정 금지)이라 환경이 갈릴 일이 없다.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_OUTPUT_TAIL = 4000

# (표시 이름, argv) — cwd는 <worktree>/backend
_GATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pytest", (sys.executable, "-m", "pytest", "-q")),
    ("ruff", (sys.executable, "-m", "ruff", "check", "src", "tests")),
)


def _default_runner(argv, *, cwd):
    return subprocess.run(  # noqa: S603 — argv는 내부 구성(게이트 커맨드)이라 신뢰
        list(argv), cwd=cwd, capture_output=True, text=True, encoding="utf-8"
    )


def run_gates(worktree: Path, *, runner=None) -> tuple[bool, str]:
    """전 게이트 그린이면 (True, ""), 첫 실패에서 (False, 출력 꼬리)."""
    run = runner if runner is not None else _default_runner
    backend = Path(worktree) / "backend"
    for name, argv in _GATES:
        proc = run(list(argv), cwd=backend)
        if proc.returncode != 0:
            output = (proc.stdout or "") + (proc.stderr or "")
            return False, f"[{name} 실패]\n{output[-_OUTPUT_TAIL + 100:]}"[:_OUTPUT_TAIL]
    return True, ""
