"""빌드 잡 오케스트레이션 — 승인된 요청을 데몬 스레드에서 완주시킨다 (스펙 §3).

background_runs._worker와 같은 생존 규약: 모든 탈출 경로가 반드시 terminal
write(finish) 하나를 가진다 — 스레드가 죽었는데 슬롯이 "building"으로 박제되면
이후 모든 빌드 요청이 영원히 거부된다.

흐름:
  building(worktree 생성 → 빌더 파견)
  → testing(diff 경계 검사 → 게이트)
  → 실패 시 retrying → building부터 **1회만** 재수행(실패 맥락을 프롬프트에)
  → 재실패 시 on_backlog(백로그 기안) + finish(failed)
  → 성공 시 merging(커밋 확인 → master no-ff 머지) → finish(ready)

경계 위반과 게이트 실패는 같은 급으로 다룬다 — 둘 다 "재시도 → 백로그"다.
빌더가 아예 예외로 죽는 경우(타임아웃·CLI 부재)도 마찬가지.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

from .boundary import check_boundary
from .gates import run_gates
from .registry import NodeBuildRegistry
from .worktree import GitWorktree

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 2  # 최초 1회 + 재시도 1회 (스펙 §3.5 — 토큰 낭비 상한)


def _seed_runtime_files(repo_root: Path, worktree: Path) -> None:
    """gitignore된 런타임 파일을 worktree에 심는다.

    라이브 실측(E2E 3차): worktree에는 ``backend/.env``(KIS·DART 키)가 없어서
    **깨끗한 master조차** 게이트 pytest의 lifespan 계열이 92 error로 죽었다 —
    빌더가 무엇을 만들었든 게이트가 항상 실패하는 구조였다. .env는 gitignore라
    diff 경계·머지에 실리지 않는다(빌더 규약도 키 하드코딩을 금지한다).
    """
    src = Path(repo_root) / "backend" / ".env"
    if src.exists():
        shutil.copy2(src, Path(worktree) / "backend" / ".env")


def start_build_job(
    registry: NodeBuildRegistry,
    build_id: str,
    *,
    repo_root: Path,
    builder,
    on_backlog: Callable[[str, str], dict],
    gates: Callable[[Path], tuple[bool, str]] = run_gates,
    worktree_factory: Callable[..., GitWorktree] = GitWorktree,
) -> None:
    """승인된 빌드를 배경 스레드로 완주시킨다. 반환은 즉시."""
    snap = registry.snapshot()
    assert snap is not None and snap["build_id"] == build_id  # approve 직후만 호출
    title = snap["title"]
    requirement_md = snap["requirement_md"]

    def _attempt(retry_context: str | None) -> tuple[bool, str, str | None]:
        """1회 시도 — (성공 여부, 실패 맥락, 머지 커밋). worktree는 매 시도 새로."""
        registry.set_stage(build_id, "building")
        wt = worktree_factory(repo_root=repo_root, build_id=build_id)
        try:
            worktree = wt.create()
            _seed_runtime_files(repo_root, worktree)
            builder.build(worktree, requirement_md, retry_context)
            registry.set_stage(build_id, "testing")
            violations = check_boundary(wt.changed_files())
            if violations:
                return False, "[diff 경계 위반]\n" + "\n".join(violations), None
            ok, output = gates(worktree)
            if not ok:
                return False, output, None
            registry.set_stage(build_id, "merging")
            if not wt.has_commits():
                return False, "빌더가 커밋을 남기지 않았다 — 머지할 변경이 없다", None
            commit = wt.merge_to_master(
                f"feat(nodebuild): {title} — AI 패널 빌드 잡 (build {build_id[:8]})"
            )
            return True, "", commit
        finally:
            wt.cleanup()  # merge_to_master 성공 시엔 내부에서 이미 정리 — 재호출 안전

    def _worker() -> None:
        try:
            # 시도별 실패를 **전부** 보존한다 — 라이브 실측(E2E 2차): 마지막
            # 실패(worktree add)만 남기니 1차의 진짜 원인이 증발해 진단 불가였다.
            failures: list[str] = []
            for attempt in range(_MAX_ATTEMPTS):
                retry_context = failures[-1] if attempt > 0 else None
                if attempt > 0:
                    registry.set_stage(build_id, "retrying")
                try:
                    ok, failure, commit = _attempt(retry_context)
                except Exception as e:  # noqa: BLE001 — 빌더/git 예외도 재시도 대상
                    logger.warning("빌드 %s 시도 %d 예외: %s", build_id, attempt + 1, e)
                    ok, failure = False, str(e)
                    commit = None
                if ok:
                    registry.finish(build_id, status="ready", commit=commit)
                    return
                logger.warning(
                    "빌드 %s 시도 %d 실패: %s", build_id, attempt + 1, failure[:500]
                )
                failures.append(failure)
            error = "\n\n".join(
                f"[시도 {i + 1}]\n{f}" for i, f in enumerate(failures)
            )
            # 재시도 소진 — 백로그로 전환해 개발 세션 경로로 넘긴다 (스펙 §3.5)
            issue_path: str | None = None
            try:
                issue = on_backlog(
                    f"[빌드 실패] {title}",
                    f"{requirement_md}\n\n## 자동 빌드 실패 기록\n```\n{error[-4000:]}\n```\n",
                )
                issue_path = issue.get("path")
            except Exception as e:  # noqa: BLE001 — 백로그 기안 실패가 종결을 막으면 안 된다
                logger.warning("빌드 %s 백로그 기안 실패: %s", build_id, e)
            registry.finish(
                build_id, status="failed", error=error, issue_path=issue_path
            )
        finally:
            # BaseException 포함 어떤 탈출이든 슬롯을 terminal로 — 박제 방지
            # (background_runs와 동일한 마지막 겹)
            snap = registry.snapshot()
            if snap is not None and snap["build_id"] == build_id and snap["status"] not in (
                "ready", "failed", "rejected"
            ):
                registry.finish(
                    build_id, status="failed", error="빌드 스레드가 비정상 종료됐다"
                )

    threading.Thread(target=_worker, name="nodebuild", daemon=True).start()
