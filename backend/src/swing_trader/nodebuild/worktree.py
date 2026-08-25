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
import shutil
import subprocess
from pathlib import Path

from .boundary import FileChange

logger = logging.getLogger(__name__)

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
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} 실패 (exit {proc.returncode}): "
                f"{(proc.stderr or proc.stdout).strip()[:2000]}"
            )
        return proc.stdout

    def create(self) -> Path:
        self._path.parent.mkdir(parents=True, exist_ok=True)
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
        # Windows 실측: git이 메타데이터는 지우고 **빈 루트 디렉토리만** 남기는
        # 경우가 있다(라이브 E2E에서 확인). 남은 껍데기는 직접 걷어낸다.
        if self._path.exists():
            shutil.rmtree(self._path, ignore_errors=True)
