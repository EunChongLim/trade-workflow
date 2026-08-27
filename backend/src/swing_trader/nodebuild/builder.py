"""ClaudeNodeBuilder — 헤드리스 개발 에이전트 어댑터 (claude -p, ADR 0009 패턴).

채팅 에이전트(agent.py)와 달리 **내장 도구를 전부 켠 채** worktree를 cwd로
claude CLI를 1회 스폰한다 — 파일을 읽고 쓰고 테스트를 돌리는 것이 일이기
때문이다. 격리는 도구 제한이 아니라 (1) worktree(사용자 저장소 불가침),
(2) 머지 전 diff 경계 검사(boundary), (3) 서버가 직접 돌리는 게이트(gates)
세 겹이 담당한다 — 에이전트 프롬프트의 규약은 안내이지 가드가 아니다.

인증은 기존 ClaudeIssueJudge와 동일한 Claude Code OAuth — API 키 비용 0원.
subprocess는 runner 주입으로 격리(테스트는 fake).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

# 허용 경로 안내 — boundary.py와 같은 목록을 프롬프트에도 싣는다(안내용).
# 진짜 가드는 머지 전 check_boundary다.
_RULES = """\
## 작업 규약 (위반 시 머지가 기계적으로 거부된다)

1. **TDD**: 실패하는 테스트를 먼저 쓰고, 최소 구현으로 통과시켜라.
2. **기존 패턴 준수**: `backend/src/swing_trader/nodes/library/`의 기존 노드를 먼저 읽고
   같은 구조(@register_node 데코레이터, Params 모델, category, docstring 한국어)로 작성하라.
   새 노드는 `backend/src/swing_trader/nodes/library/__init__.py`에 import를 추가해야 등록된다.
3. **허용 경로** — 이 밖의 파일은 절대 만들거나 수정하지 마라:
   - 신규: backend/src/swing_trader/nodes/library/**, backend/tests/**,
     backend/src/swing_trader/data_sources/**, .scratch/**
   - 수정: nodes/library/__init__.py, data_sources/__init__.py, backend/tests/**, .scratch/**
   - 삭제·개명: 금지. 의존성 추가(pyproject.toml)도 금지.
   - 특히 rule_engine·기존 노드·시드 스펙·설정·프론트엔드는 불가침이다.
4. **외부 API 키**: 환경변수/.env 참조만 — 값을 코드에 하드코딩하지 마라.
5. **LLM 판단이 필요한 노드**: ADR 0009 캐시 패턴(swing_trader/llm/judge.py 참조)을 따라라
   — 같은 입력 재실행 시 LLM 재호출 금지.
6. **완료 전 게이트**: backend/ 디렉토리에서 pytest 전체와
   `ruff check src tests`가 그린인지 직접 확인하라.
   **새 가상환경을 만들지 마라** — `uv sync`·`uv run`·`pip install` 금지. 이 작업
   디렉토리는 git worktree라 자체 .venv가 없고, 만들면 네이티브 파일 잠금으로
   정리가 실패한다. **원 저장소의 환경을 상대경로로 쓰라**: 이 worktree의
   backend/ 에서 `..\\..\\..\\backend\\.venv\\Scripts\\python -m pytest -q`
   (ruff도 같은 python으로 `-m ruff check src tests`).
7. **커밋**: 작업을 컨벤셔널 커밋 메시지로 커밋하고 종료하라. 커밋이 없으면 실패로 처리된다.
"""


def build_prompt(requirement_md: str, retry_context: str | None) -> str:
    parts = [
        "다음 요구사항의 노드를 이 저장소에 구현하라.\n",
        "## 요구사항\n",
        requirement_md.strip(),
        "\n\n",
        _RULES,
    ]
    if retry_context:
        parts.append(
            "\n## 이전 시도 실패 — 원인을 고쳐서 다시 구현하라\n"
            f"```\n{retry_context.strip()}\n```\n"
        )
    return "".join(parts)


def _default_runner(argv, *, cwd, timeout):
    return subprocess.run(  # noqa: S603 — argv는 내부 구성(claude -p)이라 신뢰
        list(argv),
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        # cp949 바이트가 섞여도 출력이 증발하지 않게 (gates._default_runner와 동일 실측)
        errors="replace",
        timeout=timeout,
    )


class ClaudeNodeBuilder:
    def __init__(self, *, model: str, timeout_sec: float, runner=None) -> None:
        self._model = model
        self._timeout_sec = float(timeout_sec)
        self._runner = runner if runner is not None else _default_runner

    def build(
        self, worktree: Path, requirement_md: str, retry_context: str | None
    ) -> None:
        """빌더 1회 파견 — 비0 종료·타임아웃이면 RuntimeError (출력 꼬리 포함)."""
        argv = [
            "claude",
            "-p",
            build_prompt(requirement_md, retry_context),
            "--model",
            self._model,
            "--dangerously-skip-permissions",
            "--no-session-persistence",
        ]
        try:
            proc = self._runner(argv, cwd=worktree, timeout=self._timeout_sec)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(
                f"빌더가 {self._timeout_sec:.0f}초 타임아웃을 넘겼다"
            ) from e
        if proc.returncode != 0:
            tail = ((proc.stderr or "") + (proc.stdout or ""))[-2000:]
            raise RuntimeError(
                f"빌더 비정상 종료 (exit {proc.returncode}): {tail}"
            )
