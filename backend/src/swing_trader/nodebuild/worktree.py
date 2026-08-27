"""GitWorktree — 빌더 에이전트의 격리 작업 공간 (스펙 §3.2).

빌더는 사용자 저장소 상태를 절대 건드리지 않는다: master를 베이스로 한
`nodebuild/<build_id>` 브랜치의 worktree에서만 작업하고, 게이트 그린일 때만
본 저장소 master에 no-ff 머지된다. 실패하면 worktree·브랜치째 폐기 —
흔적이 남지 않는다.

diff 수집은 커밋분(master...HEAD)과 미커밋분(status --porcelain)을 합친다 —
빌더가 커밋을 빼먹은 파일도 경계 검사(boundary.check_boundary)가 전량 봐야
한다.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
from pathlib import Path

from .boundary import FileChange

logger = logging.getLogger(__name__)


def _rmtree_robust(path: Path) -> None:
    """Windows 읽기전용(.pyd 등)까지 지우는 rmtree — 실패 파일은 로그만.

    라이브 실측(E2E 2차): 빌더가 worktree에 만든 .venv의 네이티브 DLL이
    읽기전용/잠금이라 ``ignore_errors=True`` rmtree가 조용히 남겼고, 재시도의
    ``worktree add``가 'already exists'로 죽었다. 읽기전용은 여기서 풀어 지우고,
    진짜 잠금(실행 중 프로세스)은 어쩔 수 없이 남는다 — 그건 create()의
    선청소가 다시 시도한다.
    """

    def _onexc(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError as e:
            logger.warning("worktree 잔재 삭제 실패(잠김?): %s — %s", p, e)

    if path.exists():
        shutil.rmtree(path, onexc=_onexc)

# worktree 모음 디렉토리 — 저장소 루트 아래(.gitignore 대상 아님: worktree라
# git이 스스로 무시한다... 는 틀렸고, 실제로는 untracked로 보인다. 저장소
# 밖(형제 경로)에 두면 사용자가 지워버릴 위험이 있어 루트 아래 고정 이름을
# 쓰고 .gitignore에 등록한다(main 저장소 쪽 배선에서).
WORKTREES_DIRNAME = ".nodebuild-worktrees"


class GitWorktree:
    def __init__(self, *, repo_root: Path, build_id: str) -> None:
        self._repo = Path(repo_root)
        self._build_id = build_id
        self._branch = f"nodebuild/{build_id}"
        self._path = self._repo / WORKTREES_DIRNAME / build_id

    @property
    def path(self) -> Path:
        return self._path

    @property
    def branch(self) -> str:
        return self._branch

    def _git(self, cwd: Path, *args: str) -> str:
        proc = subprocess.run(  # noqa: S603 — argv는 내부 구성(git)이라 신뢰
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            # cp949 바이트가 섞여도 출력이 증발하지 않게 (gates._default_runner와 동일 실측)
            errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} 실패 (exit {proc.returncode}): "
                f"{(proc.stderr or proc.stdout).strip()[:2000]}"
            )
        return proc.stdout

    def create(self) -> Path:
        """worktree 생성 — **멱등**: 같은 build_id의 이전 시도 잔재를 걷어내고 만든다.

        재시도(잡의 2차 시도)는 같은 build_id로 다시 create()를 부른다. 이전
        시도의 정리가 부분 실패했으면(잠긴 파일 등) 디렉토리·브랜치가 남아
        ``worktree add``가 'already exists'로 죽는다 — 그래서 add 전에 남은
        등록·디렉토리·브랜치를 순서대로 청소한다.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists():
            try:
                self._git(self._repo, "worktree", "remove", "--force", str(self._path))
            except RuntimeError:
                pass  # 등록이 이미 없거나 파일 잠김 — 아래 rmtree·prune이 이어받는다
            _rmtree_robust(self._path)
            try:
                self._git(self._repo, "worktree", "prune")
            except RuntimeError:
                pass
        try:
            self._git(self._repo, "branch", "-D", self._branch)
        except RuntimeError:
            pass  # 브랜치 잔재 없음 — 정상
        self._git(
            self._repo,
            "worktree", "add", str(self._path), "-b", self._branch, "master",
        )
        return self._path

    def changed_files(self) -> list[FileChange]:
        """master 대비 커밋분 + 미커밋분 전량 — 경계 검사의 입력."""
        changes: dict[str, str] = {}
        # 커밋분: name-status (R은 "R100\told\tnew" 형태 — old를 R로 기록)
        out = self._git(self._path, "diff", "--name-status", "master...HEAD")
        for line in out.splitlines():
            parts = line.split("\t")
            if not parts or not parts[0]:
                continue
            status = parts[0][0]  # A/M/D/R(유사도 숫자 제거)
            path = parts[1]
            changes[path] = status
            if status == "R" and len(parts) > 2:
                changes[parts[2]] = "R"
        # 미커밋분: porcelain ("?? path" = untracked → A, " M path" 등).
        # -uall 필수 — 없으면 통째로 untracked인 디렉토리가 "?? dir/"로 접혀
        # 파일 경로가 뭉개지고, 경계 검사가 디렉토리 문자열로 오판한다(실측).
        out = self._git(self._path, "status", "--porcelain", "-uall")
        for line in out.splitlines():
            if len(line) < 4:
                continue
            code, path = line[:2], line[3:].strip().strip('"')
            if code == "??":
                changes[path] = "A"
            else:
                letter = (code.strip() or "M")[0]
                # 커밋에서 A였던 파일의 후속 수정은 A 유지(신규 파일이라는 사실이 우선)
                if changes.get(path) != "A":
                    changes[path] = "M" if letter not in ("A", "D", "R") else letter
        # FileChange 규약 = (status, path) — boundary.check_boundary의 입력 순서
        return sorted(((s, p) for p, s in changes.items()), key=lambda t: t[1])

    def has_commits(self) -> bool:
        out = self._git(self._path, "rev-list", "--count", "master..HEAD")
        return int(out.strip() or "0") > 0

    def merge_to_master(self, message: str) -> str:
        """본 저장소 master에 no-ff 머지. 충돌 시 abort로 원복 후 RuntimeError."""
        try:
            self._git(self._repo, "merge", "--no-ff", self._branch, "-m", message)
        except RuntimeError as e:
            # 충돌 잔해를 남기지 않는다 — abort 실패는 로그만(이미 실패 보고 중)
            try:
                self._git(self._repo, "merge", "--abort")
            except RuntimeError:
                logger.warning("merge --abort 실패 — 본 저장소 상태를 확인하라")
            raise RuntimeError(f"master 머지 실패: {e}") from e
        commit = self._git(self._repo, "rev-parse", "HEAD").strip()
        self.cleanup()
        return commit

    def cleanup(self) -> None:
        """worktree·브랜치 폐기 — 실패는 치명 아님(로그만). 머지 여부와 무관하게 안전."""
        for args in (
            ("worktree", "remove", "--force", str(self._path)),
            ("branch", "-D", self._branch),
        ):
            try:
                self._git(self._repo, *args)
            except RuntimeError as e:
                # 이미 정리됐거나(머지 후 재호출) 잠긴 파일 — 다음 기동에서 prune 가능
                logger.debug("worktree 정리 건너뜀 (%s): %s", " ".join(args), e)
        # Windows 실측: git이 메타데이터는 지우고 디렉토리(빈 루트, 또는 잠긴
        # .venv 네이티브 파일)를 남기는 경우가 있다(라이브 E2E 2회 확인).
        # 읽기전용까지 풀어 직접 걷어낸다 — 그래도 남으면 create()의 선청소가
        # 다음 시도에서 다시 지운다.
        _rmtree_robust(self._path)
